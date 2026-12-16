"""Создаёт учебный дашборд такси через REST API Superset."""

import json
import os
import sys
from http.cookiejar import CookieJar
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

TITLE = "Такси — аналитика поездок"
SLUG = "taxi-analytics"
DATASETS = {
    "taxi_trips_minute": """
        SELECT m.minute AS event_time, c.city_name AS city_name,
               m.trips_count AS trips_count
        FROM taxi.mv_trips_per_minute AS m
        LEFT JOIN taxi.dim_cities AS c ON c.city_id = m.city_id
    """,
    "taxi_city_hourly": """
        SELECT m.hour AS event_time, c.city_name AS city_name,
               m.trips_count AS trips_count, m.completed_count AS completed_count,
               m.cancelled_count AS cancelled_count, m.fare_sum AS fare_sum
        FROM taxi.mv_city_hourly AS m
        LEFT JOIN taxi.dim_cities AS c ON c.city_id = m.city_id
    """,
    "taxi_zone_flows": """
        SELECT m.hour AS event_time, c.city_name AS city_name,
               m.pickup_zone_id AS pickup_zone_id, m.dropoff_zone_id AS dropoff_zone_id,
               p.zone_name AS pickup_zone, d.zone_name AS dropoff_zone,
               m.trips_count AS trips_count
        FROM taxi.mv_zone_flows AS m
        LEFT ANY JOIN taxi.dim_zones AS p ON p.zone_id = m.pickup_zone_id
        LEFT ANY JOIN taxi.dim_zones AS d ON d.zone_id = m.dropoff_zone_id
        LEFT ANY JOIN taxi.dim_cities AS c ON c.city_id = p.city_id
    """,
    "taxi_driver_daily": """
        SELECT toDateTime(m.day) AS event_time, c.city_name AS city_name,
               concat(d.full_name, ' #', toString(m.driver_id)) AS driver,
               m.fare_sum AS fare_sum
        FROM taxi.mv_driver_daily AS m
        LEFT JOIN taxi.dim_drivers AS d ON d.driver_id = m.driver_id
        LEFT JOIN taxi.dim_cities AS c ON c.city_id = d.home_city_id
    """,
}


class ProvisioningError(Exception):
    """Superset не подтвердил операцию."""


class Superset:
    def __init__(self, base_url):
        self.base_url = base_url.rstrip("/")
        # CSRF-токен связан с сессионной cookie. Сохраняем её между запросами.
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))
        self.headers = {
            "Content-Type": "application/json",
            "Referer": self.base_url + "/",
        }

    def request(self, method, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        request = Request(
            self.base_url + "/api/v1/" + path, data, self.headers, method=method
        )
        try:
            with self.opener.open(request, timeout=40) as response:
                return json.loads(response.read() or "{}")
        except HTTPError as exc:
            detail = ""
            # Ответы авторизации и подключения могут содержать учётные данные.
            if path.startswith(("dataset/", "chart/", "dashboard/")):
                detail = " " + exc.read(1200).decode(errors="replace")
            raise ProvisioningError(
                f"{method} {path}: HTTP {exc.code}{detail}"
            ) from None
        except URLError as exc:
            raise ProvisioningError(f"{method} {path}: {exc.reason}") from None

    def authenticate(self):
        token = self.request(
            "POST",
            "security/login",
            {
                "username": os.environ["SUPERSET_ADMIN_USER"],
                "password": os.environ["SUPERSET_ADMIN_PASSWORD"],
                "provider": "db",
            },
        )["access_token"]
        self.headers["Authorization"] = f"Bearer {token}"
        self.headers["X-CSRFToken"] = self.request("GET", "security/csrf_token/")[
            "result"
        ]

    def ensure(self, resource, key, payload):
        """Повторный запуск продолжает работу с теми же объектами Superset."""
        page = 0
        while True:
            query = urlencode({"q": f"(page:{page},page_size:100)"})
            response = self.request("GET", f"{resource}/?{query}")
            for item in response["result"]:
                if item.get(key) == payload[key]:
                    print(f"{resource}: {payload[key]} (id={item['id']}, существует)")
                    return item["id"]
            page += 1
            if page * 100 >= response["count"]:
                break

        object_id = self.request("POST", f"{resource}/", payload)["id"]
        print(f"{resource}: {payload[key]} (id={object_id}, создан)")
        return object_id


def sql_metric(expression, label):
    return {"expressionType": "SQL", "sqlExpression": expression, "label": label}


def chart_payload(
    title,
    viz,
    dataset_id,
    dashboard_id,
    *,
    columns,
    metrics,
    form_options,
    query_options,
    row_limit=10000,
):
    form = {
        "datasource": f"{dataset_id}__table",
        "viz_type": viz,
        "granularity_sqla": "event_time",
        "time_range": "No filter",
        "adhoc_filters": [],
        "row_limit": row_limit,
        **form_options,
    }
    query = {
        "granularity": "event_time",
        "time_range": "No filter",
        "columns": columns,
        "metrics": metrics,
        "row_limit": row_limit,
        "extras": {},
        **query_options,
    }
    return {
        "slice_name": title,
        "viz_type": viz,
        "datasource_id": dataset_id,
        "datasource_type": "table",
        "dashboards": [dashboard_id],
        "params": json.dumps(form),
        "query_context": json.dumps(
            {
                "datasource": {"id": dataset_id, "type": "table"},
                "force": False,
                "queries": [query],
                "form_data": form,
                "result_format": "json",
                "result_type": "full",
            }
        ),
    }


def create_charts(api, dashboard_id, datasets):
    minute = datasets["taxi_trips_minute"]
    city = datasets["taxi_city_hourly"]
    driver = datasets["taxi_driver_daily"]
    zones = datasets["taxi_zone_flows"]

    trips = sql_metric("SUM(trips_count)", "Поездки")
    avg_fare = sql_metric(
        "SUM(fare_sum) / nullIf(SUM(completed_count), 0)", "Средний тариф"
    )
    revenue = sql_metric("SUM(fare_sum)", "Выручка")
    previous_hour_between_zones = (
        "event_time = toStartOfHour(now()) - INTERVAL 1 HOUR "
        "AND pickup_zone_id != dropoff_zone_id"
    )

    chart_specs = [
        chart_payload(
            "Поездки по минутам",
            "echarts_timeseries_line",
            minute,
            dashboard_id,
            columns=["event_time"],
            metrics=[trips],
            form_options={
                "x_axis": "event_time",
                "time_grain_sqla": "PT1M",
                "metrics": [trips],
                "groupby": [],
                "show_legend": False,
                "y_axis_format": ",d",
            },
            query_options={"orderby": [["event_time", True]]},
        ),
        chart_payload(
            "Средний тариф по городам",
            "echarts_timeseries_bar",
            city,
            dashboard_id,
            columns=["city_name"],
            metrics=[avg_fare],
            form_options={
                "x_axis": "city_name",
                "xAxisLabelRotation": 45,
                "metrics": [avg_fare],
                "groupby": [],
                "show_legend": False,
                "y_axis_format": ",.0f",
            },
            query_options={},
        ),
        chart_payload(
            "Топ-10 водителей по выручке",
            "table",
            driver,
            dashboard_id,
            columns=["driver"],
            metrics=[revenue],
            form_options={
                "query_mode": "aggregate",
                "groupby": ["driver"],
                "metrics": [revenue],
                "order_by_cols": [],
                "timeseries_limit_metric": revenue,
                "order_desc": True,
                "column_config": {"Выручка": {"d3NumberFormat": ",.0f"}},
            },
            query_options={"orderby": [[revenue, False]]},
            row_limit=10,
        ),
        chart_payload(
            "Межрайонные поездки за предыдущий час",
            "big_number_total",
            zones,
            dashboard_id,
            columns=[],
            metrics=[trips],
            form_options={
                "metric": trips,
                "y_axis_format": ",d",
                "adhoc_filters": [
                    {
                        "clause": "WHERE",
                        "expressionType": "SQL",
                        "sqlExpression": previous_hour_between_zones,
                    }
                ],
            },
            query_options={"extras": {"where": previous_hour_between_zones}},
        ),
    ]
    return [
        (api.ensure("chart", "slice_name", spec), spec["slice_name"])
        for spec in chart_specs
    ]


def dashboard_layout(charts):
    # Сетка Superset состоит из 12 колонок. Верхняя строка отдана временному ряду.
    root, grid = "ROOT_ID", "GRID_ID"
    layout = {
        "DASHBOARD_VERSION_KEY": "v2",
        root: {"id": root, "type": "ROOT", "children": [grid]},
        grid: {"id": grid, "type": "GRID", "children": [], "parents": [root]},
        "HEADER_ID": {"id": "HEADER_ID", "type": "HEADER", "meta": {"text": TITLE}},
    }
    for index, row in enumerate(((charts[0], charts[3]), charts[1:3]), 1):
        row_id = f"ROW-{index}"
        layout[grid]["children"].append(row_id)
        layout[row_id] = {
            "id": row_id,
            "type": "ROW",
            "parents": [root, grid],
            "children": [],
            "meta": {"background": "BACKGROUND_TRANSPARENT"},
        }
        widths = (8, 4) if index == 1 else (6, 6)
        for (chart_id, title), width in zip(row, widths, strict=True):
            node_id = f"CHART-{chart_id}"
            layout[row_id]["children"].append(node_id)
            layout[node_id] = {
                "id": node_id,
                "type": "CHART",
                "children": [],
                "parents": [root, grid, row_id],
                "meta": {
                    "chartId": chart_id,
                    "sliceName": title,
                    "width": width,
                    "height": 50,
                },
            }
    return layout


def native_filters(dataset_id, time_excluded=()):
    common = {
        "type": "NATIVE_FILTER",
        "scope": {"rootPath": ["ROOT_ID"], "excluded": []},
        "cascadeParentIds": [],
        "defaultDataMask": {"extraFormData": {}, "filterState": {}},
    }
    return [
        {
            **common,
            "id": "NATIVE_FILTER-TAXI_CITY",
            "name": "Город",
            "filterType": "filter_select",
            "targets": [{"datasetId": dataset_id, "column": {"name": "city_name"}}],
            "controlValues": {"multiSelect": True, "enableEmptyFilter": False},
        },
        {
            **common,
            "scope": {"rootPath": ["ROOT_ID"], "excluded": list(time_excluded)},
            "id": "NATIVE_FILTER-TAXI_TIME",
            "name": "Период",
            "filterType": "filter_time",
            "targets": [{}],
            "controlValues": {},
        },
    ]


def provision():
    api = Superset(os.environ["SUPERSET_URL"])
    api.authenticate()
    user = quote(os.environ["CLICKHOUSE_USER"], safe="")
    password = quote(os.environ["CLICKHOUSE_PASSWORD"], safe="")
    database_id = api.ensure(
        "database",
        "database_name",
        {
            "database_name": "ClickHouse Taxi",
            "sqlalchemy_uri": f"clickhousedb://{user}:{password}@clickhouse:8123/taxi",
        },
    )
    datasets = {
        name: api.ensure(
            "dataset",
            "table_name",
            {
                "table_name": name,
                "database": database_id,
                "schema": "taxi",
                "sql": sql.strip(),
            },
        )
        for name, sql in DATASETS.items()
    }
    dashboard_id = api.ensure(
        "dashboard", "slug", {"dashboard_title": TITLE, "slug": SLUG}
    )
    charts = create_charts(api, dashboard_id, datasets)

    dashboard = api.request("GET", f"dashboard/{dashboard_id}")["result"]
    layout = dashboard_layout(charts)
    metadata = json.loads(dashboard.get("json_metadata") or "{}")
    metadata.update(
        {
            # Superset synchronizes dashboard chart membership from metadata.positions.
            "positions": layout,
            "refresh_frequency": 30,
            "native_filter_configuration": native_filters(
                datasets["taxi_trips_minute"],
                time_excluded=[charts[3][0]],
            ),
        }
    )
    api.request(
        "PUT",
        f"dashboard/{dashboard_id}",
        {
            "published": True,
            "position_json": json.dumps(layout),
            "json_metadata": json.dumps(metadata),
        },
    )
    print(f"Дашборд готов: /superset/dashboard/{SLUG}/")


if __name__ == "__main__":
    try:
        provision()
    except (ProvisioningError, KeyError) as error:
        sys.exit(f"Ошибка настройки Superset: {error}")

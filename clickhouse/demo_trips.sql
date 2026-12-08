-- Данные для демонстрации на отдельном пустом томе ClickHouse.
USE taxi;

INSERT INTO dim_cities VALUES
    (1, 'Vladivostok', 'Asia/Vladivostok', 1.1, 1),
    (2, 'Moscow', 'Europe/Moscow', 1.4, 3),
    (3, 'Novosibirsk', 'Asia/Novosibirsk', 1.2, 1.5),
    (4, 'Kazan', 'Europe/Moscow', 1.1, 1.2),
    (5, 'Yekaterinburg', 'Asia/Yekaterinburg', 1.2, 1.4);

INSERT INTO dim_zones
SELECT city_id * 100 + zone, city_id,
       if(zone = 1, 'Центр', 'Жилой район'),
       if(zone = 1, 'center', 'residential')
FROM dim_cities
CROSS JOIN (SELECT number + 1 AS zone FROM numbers(2)) AS demo_zones;

INSERT INTO dim_service_types VALUES
    (1, 'economy', 'passenger', 99, 22, 6),
    (2, 'comfort', 'passenger', 159, 30, 8),
    (3, 'delivery', 'delivery', 149, 24, 5);

INSERT INTO dim_trip_statuses VALUES
    (1, 'completed'), (2, 'cancelled'), (3, 'no_show');

INSERT INTO dim_drivers
SELECT number + 1, concat('Демо-водитель ', toString(number + 1)),
       toUInt8(1 + number % 5),
       ['economy', 'comfort', 'delivery'][1 + intDiv(number, 5) % 3],
       4.5 + (number % 6) / 10, toDateTime(today() - 180)
FROM numbers(45);

INSERT INTO fact_trips (
    trip_id, started_at, driver_id, city_id, pickup_zone_id, dropoff_zone_id,
    service_type_id, status_id, distance_km, duration_min, surge, fare, tip,
    trip_rating, is_anomaly
)
WITH
    toUInt32(1 + cityHash64(number, 'driver') % 45) AS driver,
    1 + (driver - 1) % 5 AS city,
    1 + intDiv(driver - 1, 5) % 3 AS service,
    multiIf(number % 50 = 0, 3, number % 9 = 0, 2, 1) AS status,
    0.8 + (cityHash64(number, 'distance') % 245) / 10 AS distance,
    number % 101 = 7 AND status = 1 AS anomaly,
    if(anomaly, distance / 3.2, 3 + distance * 1.5) AS duration,
    1 + (cityHash64(number, 'surge') % 9) / 10 AS surge_factor,
    1 + cityHash64(number, 'pickup') % 2 AS pickup,
    1 + cityHash64(number, 'dropoff') % 2 AS dropoff
SELECT generateUUIDv4(),
       now() - toIntervalSecond(cityHash64(number, 'time') % 86400),
       driver, city, city * 100 + pickup, city * 100 + dropoff,
       service, status, distance, duration,
       surge_factor,
       if(status = 1, (95 + distance * 22 + duration * 7) * surge_factor, 0),
       if(status = 1 AND number % 4 = 0, 40, 0),
       if(status = 1, 4 + number % 2, 0),
       anomaly
FROM numbers(7200);

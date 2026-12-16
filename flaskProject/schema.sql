-- 建库建表脚本（新环境初始化用）
CREATE DATABASE IF NOT EXISTS my_db DEFAULT CHARACTER SET utf8mb4;

USE my_db;

CREATE TABLE IF NOT EXISTS mqtt_data (
  id bigint NOT NULL AUTO_INCREMENT,
  device_id varchar(64) NOT NULL,
  temperature decimal(6,2) DEFAULT NULL,
  humidity decimal(6,2) DEFAULT NULL,
  created_at datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 示例数据：dev1、dev2 各 5 条
INSERT INTO mqtt_data (device_id, temperature, humidity, created_at) VALUES
('dev1', 25.50, 59.00, NOW() - INTERVAL 8 SECOND),
('dev1', 25.60, 58.80, NOW() - INTERVAL 6 SECOND),
('dev1', 25.70, 58.50, NOW() - INTERVAL 4 SECOND),
('dev1', 25.80, 58.00, NOW() - INTERVAL 2 SECOND),
('dev1', 25.90, 57.60, NOW() - INTERVAL 0 SECOND),
('dev2', 22.10, 65.00, NOW() - INTERVAL 8 SECOND),
('dev2', 22.30, 64.50, NOW() - INTERVAL 6 SECOND),
('dev2', 22.40, 64.00, NOW() - INTERVAL 4 SECOND),
('dev2', 22.60, 63.50, NOW() - INTERVAL 2 SECOND),
('dev2', 22.80, 63.00, NOW() - INTERVAL 0 SECOND);

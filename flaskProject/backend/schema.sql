-- 建库建表脚本（新环境初始化用）
-- 已有数据库升级请执行 migrations/20261217_add_co2_smoke_alarm.sql
CREATE DATABASE IF NOT EXISTS my_db DEFAULT CHARACTER SET utf8mb4;

USE my_db;

CREATE TABLE IF NOT EXISTS mqtt_data (
  id bigint NOT NULL AUTO_INCREMENT,
  device_id varchar(64) NOT NULL,
  temperature decimal(6,2) DEFAULT NULL,
  humidity decimal(6,2) DEFAULT NULL,
  co2 int DEFAULT NULL COMMENT 'CO2 浓度 (ppm)',
  smoke tinyint DEFAULT NULL COMMENT '烟感：0 正常，1 烟雾',
  alarm tinyint DEFAULT NULL COMMENT '报警：0 正常，1 报警',
  created_at datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 用户账号独立存储，不关联或修改传感器记录
CREATE TABLE IF NOT EXISTS users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(32) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 示例数据：dev1、dev2 各 5 条，包含温度报警和烟雾报警各一条
INSERT INTO mqtt_data (device_id, temperature, humidity, co2, smoke, alarm, created_at) VALUES
('dev1', 25.50, 59.00, 520, 0, 0, NOW() - INTERVAL 8 SECOND),
('dev1', 25.60, 58.80, 540, 0, 0, NOW() - INTERVAL 6 SECOND),
('dev1', 25.70, 58.50, 560, 0, 0, NOW() - INTERVAL 4 SECOND),
('dev1', 36.40, 56.00, 620, 0, 1, NOW() - INTERVAL 2 SECOND),
('dev1', 26.10, 57.20, 580, 0, 0, NOW() - INTERVAL 0 SECOND),
('dev2', 22.10, 65.00, 480, 0, 0, NOW() - INTERVAL 8 SECOND),
('dev2', 22.30, 64.50, 500, 0, 0, NOW() - INTERVAL 6 SECOND),
('dev2', 22.40, 64.00, 520, 0, 0, NOW() - INTERVAL 4 SECOND),
('dev2', 22.60, 63.50, 900, 1, 1, NOW() - INTERVAL 2 SECOND),
('dev2', 22.80, 63.00, 510, 0, 0, NOW() - INTERVAL 0 SECOND);

-- 已有数据库升级脚本：为 my_db.mqtt_data 增加 CO2、烟感、报警字段
-- 只需执行一次：mysql -u root -p < flaskProject/backend/migrations/20261217_add_co2_smoke_alarm.sql
USE my_db;

ALTER TABLE mqtt_data
  ADD COLUMN co2 int DEFAULT NULL COMMENT 'CO2 浓度 (ppm)' AFTER humidity,
  ADD COLUMN smoke tinyint DEFAULT NULL COMMENT '烟感：0 正常，1 烟雾' AFTER co2,
  ADD COLUMN alarm tinyint DEFAULT NULL COMMENT '报警：0 正常，1 报警' AFTER smoke;

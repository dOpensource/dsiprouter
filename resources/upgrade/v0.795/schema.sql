--
-- Schema changes of the kamailio DB (v0.795)
-- Safe to re-run: tables are created only when missing and existing rows are never dropped.
-- The rows are corrected separately in repair.sql, after the saved rows are restored.
--

-- tables of the Voice AI Agents and Numbers modules, unchanged since v0.793
-- column definitions mirror gui/modules/agents/db/dsip_agent.py and gui/modules/numbers/db/dsip_number.py
-- python-side model defaults are not emitted as DDL defaults, except server_default values
CREATE TABLE IF NOT EXISTS `dsip_agent` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` varchar(255) NOT NULL,
  `type` varchar(128) NOT NULL,
  `project_id` varchar(255) NOT NULL,
  `greeting_message` varchar(512) NOT NULL,
  `instructions` varchar(1024) NOT NULL,
  `instructions_id` int(11) NOT NULL,
  `guardrails` varchar(255) NOT NULL,
  `training_website` varchar(255) NOT NULL,
  `tools` varchar(255) NOT NULL,
  `callback_email` varchar(255) NOT NULL,
  `did_mapping` varchar(255) NOT NULL,
  `deployment_type` varchar(255) NOT NULL,
  `deployment_profile_id` int(11) NOT NULL,
  `container_name` varchar(255) NOT NULL,
  `container_port` varchar(64) NOT NULL,
  `container_port_mapped` varchar(64) NOT NULL,
  `image_name` varchar(255) NOT NULL,
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  `modified_at` datetime DEFAULT CURRENT_TIMESTAMP,
  `status` int(11) NOT NULL,
  `error` varchar(200) NOT NULL,
  `webhook_secret` varchar(255) NOT NULL,
  `agent_services_api_key` varchar(255) NOT NULL,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `dsip_agent_instruction` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `name` varchar(255) NOT NULL,
  `project_type` varchar(255) NOT NULL,
  `instructions` varchar(4096) NOT NULL,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `dsip_number` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `did` varchar(64) NOT NULL,
  `status` varchar(64) NULL,
  `carrier` varchar(128) NULL,
  `pool` varchar(128) NULL,
  `assigned_length` varchar(256) NULL,
  `assigned_reference_id` varchar(256) NULL,
  `assigned_date` datetime NULL,
  `date_created` datetime NULL,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- IP addresses of the carriers that are configured with a hostname, same as kamailio/defaults/dsip_dns_mapping.sql
CREATE TABLE IF NOT EXISTS `dsip_dns_mapping` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `addr_id` INT UNSIGNED NOT NULL,
  `hostname` VARCHAR(253) NOT NULL,
  `addresses` TEXT NOT NULL,
  `refreshed` INT UNSIGNED NOT NULL DEFAULT 0,
  `revision` INT UNSIGNED NOT NULL DEFAULT 0,
  PRIMARY KEY (`id`),
  UNIQUE KEY (`addr_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8;

-- triggers that did not work on MySQL, same as in kamailio/defaults/dr_gateways.sql and kamailio/defaults/dsip_gwgroup2lb.sql

-- update dr_gateways attrs column when entry created
DROP TRIGGER IF EXISTS insert_dr_gateways;
DELIMITER //
CREATE TRIGGER insert_dr_gateways
  BEFORE INSERT
  ON dr_gateways
  FOR EACH ROW
BEGIN
  DECLARE v_gwid int unsigned;

  -- set explicit defaults
  IF (NEW.gwid = 0) THEN
    SET NEW.gwid = NULL;
  END IF;
  IF (NEW.attrs IS NULL) THEN
    SET NEW.attrs = '';
  END IF;

  -- the next gwid is only looked up for the first row, the ids of all rows are reserved when the statement starts
  -- NOW() does not change within a statement, the variables of a previous statement on this connection are outdated
  IF NOT (@new_gwid_time <=> CAST(NOW(6) AS char)) THEN
    -- MySQL 8+ caches auto_increment for 24 hours by default, other versions ignore the next line
    /*!80000 SET SESSION information_schema_stats_expiry = 0; */
    SET @new_gwid = COALESCE((
      SELECT auto_increment
      FROM information_schema.tables
      WHERE table_name = 'dr_gateways' AND table_schema = DATABASE()), 1);
    SET @new_gwid_time = CAST(NOW(6) AS char);
  END IF;

  -- if gwid is not set it is NULL in MariaDB and 0 in MySQL
  SET v_gwid = COALESCE(NULLIF(NEW.gwid, 0), @new_gwid);

  -- only rewrite gwid,type part of attrs
  SET NEW.attrs = CONCAT(CAST(v_gwid AS char), ',', CAST(NEW.type AS char),
                         SUBSTRING(NEW.attrs, LENGTH(SUBSTRING_INDEX(NEW.attrs, ',', 2)) + 1));
  SET @new_gwid = GREATEST(@new_gwid, v_gwid + 1);

END;//
DELIMITER ;

-- create dsip_gwgroup2lb entry when dr_gw_lists entry created with lb or lb_ext fields in description
DROP TRIGGER IF EXISTS insert_gwgroup2lb;
DELIMITER //
CREATE TRIGGER insert_gwgroup2lb
  AFTER INSERT
  ON dr_gw_lists
  FOR EACH ROW
BEGIN
  DECLARE v_setid varchar(255);

  -- value of the last lb or lb_ext field, REGEXP_REPLACE() can not be used because MySQL and MariaDB differ
  SET v_setid = SUBSTRING_INDEX(SUBSTRING_INDEX(
    CONCAT(',', REPLACE(NEW.description, 'lb_ext:', 'lb:')), ',lb:', -1), ',', 1);

  IF v_setid REGEXP '^[0-9]+$' THEN
    REPLACE INTO dsip_gwgroup2lb
      VALUES (CAST(NEW.id AS char), v_setid, DEFAULT, DEFAULT, DEFAULT);
  END IF;
END; //
DELIMITER ;

-- update dsip_gwgroup2lb entry when dr_gw_lists entry description is updated
DROP TRIGGER IF EXISTS update_gwgroup2lb;
DELIMITER //
CREATE TRIGGER update_gwgroup2lb
  AFTER UPDATE
  ON dr_gw_lists
  FOR EACH ROW
BEGIN
  DECLARE v_gwgroupid varchar(64) DEFAULT NULL;
  DECLARE v_setid varchar(255) DEFAULT NULL;

  -- always update description changed
  IF NOT (NEW.description <=> OLD.description) THEN
    -- in case the gwgroupid changed
    SET v_gwgroupid = CAST(COALESCE(NEW.id, OLD.id) AS char);

    -- value of the last lb or lb_ext field, REGEXP_REPLACE() can not be used because MySQL and MariaDB differ
    SET v_setid = SUBSTRING_INDEX(SUBSTRING_INDEX(
      CONCAT(',', REPLACE(NEW.description, 'lb_ext:', 'lb:')), ',lb:', -1), ',', 1);

    -- make sure we have a setid
    IF v_setid REGEXP '^[0-9]+$' THEN
      INSERT INTO dsip_gwgroup2lb VALUES(v_gwgroupid, v_setid, DEFAULT, DEFAULT, DEFAULT)
                                  ON DUPLICATE KEY UPDATE setid=v_setid;
    END IF;
  END IF;
END; //
DELIMITER ;

-- update dsip_gwgroup2lb when dr_rules are updated
DROP TRIGGER IF EXISTS update_rule_gwgroup2lb;
DELIMITER //
CREATE TRIGGER update_rule_gwgroup2lb
  AFTER UPDATE
  ON dr_rules
  FOR EACH ROW
BEGIN
  DECLARE v_gwgroupid varchar(64) DEFAULT NULL;
  DECLARE v_description varchar(255) DEFAULT '';
  DECLARE v_groupid varchar(255) DEFAULT '';

  SET v_gwgroupid = REPLACE(COALESCE(NEW.gwlist, OLD.gwlist), '#', '');
  SET v_description = COALESCE(NEW.description, OLD.description);
  SET v_groupid = COALESCE(NEW.groupid, OLD.groupid);

  -- only inbound routes can have load balancing associated with it
  IF (v_groupid = 9000) THEN
    IF (v_description REGEXP 'lb_enabled:1(,|$)') THEN
      UPDATE dsip_gwgroup2lb SET enabled = '1' WHERE gwgroupid = v_gwgroupid;
    ELSE
      UPDATE dsip_gwgroup2lb SET enabled = '0' WHERE gwgroupid = v_gwgroupid;
    END IF;
  END IF;
END; //
DELIMITER ;

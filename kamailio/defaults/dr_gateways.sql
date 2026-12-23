-- update dr_gateways schema
ALTER TABLE dr_gateways
  MODIFY COLUMN `address` VARCHAR(253) NOT NULL,
  MODIFY COLUMN `pri_prefix` VARCHAR(64) NOT NULL DEFAULT '',
  MODIFY COLUMN `attrs` VARCHAR(255) NOT NULL DEFAULT '',
  MODIFY COLUMN `description` VARCHAR(255) NOT NULL DEFAULT '';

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

-- update dr_gateways attrs column when entry updated
DROP TRIGGER IF EXISTS update_dr_gateways;
DELIMITER //
CREATE TRIGGER update_dr_gateways
  BEFORE UPDATE
  ON dr_gateways
  FOR EACH ROW
BEGIN

  -- only rewrite gwid,type part of attrs
  SET NEW.attrs = CONCAT(CAST(NEW.gwid AS char), ',', CAST(NEW.type AS char),
                         SUBSTRING(NEW.attrs, LENGTH(SUBSTRING_INDEX(NEW.attrs, ',', 2)) + 1));

END;//
DELIMITER ;

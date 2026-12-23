--
-- Corrects rows the triggers of previous versions wrote (v0.795)
-- Safe to re-run: rows that are already right are not changed.
-- Has to run after schema.sql and after the saved rows are restored, dsip_gwgroup2lb is restored as it was.
--

-- attrs has to start with the gwid and type of the gateway, on MySQL the gwid was 0
UPDATE dr_gateways SET attrs = attrs;

-- the dispatcher set is the last lb or lb_ext field of the description, on MySQL it was always 1
UPDATE dsip_gwgroup2lb lb JOIN dr_gw_lists gl ON gl.id = lb.gwgroupid
  SET lb.setid = SUBSTRING_INDEX(SUBSTRING_INDEX(CONCAT(',', REPLACE(gl.description, 'lb_ext:', 'lb:')), ',lb:', -1), ',', 1)
  WHERE gl.description REGEXP '(^|,)(lb|lb_ext):[0-9]+';

-- on MySQL changing load balancing on an existing inbound route had no effect
-- groups with inbound routes that do not agree are left as they are, MariaDB does not run this statement
/*!50700 UPDATE dsip_gwgroup2lb lb JOIN (
    SELECT REPLACE(gwlist, '#', '') AS gwgroupid, MAX(description REGEXP 'lb_enabled:1(,|$)') AS enabled
    FROM dr_rules
    WHERE groupid = '9000'
    GROUP BY gwlist
    HAVING MIN(description REGEXP 'lb_enabled:1(,|$)') = MAX(description REGEXP 'lb_enabled:1(,|$)')
  ) r ON r.gwgroupid = lb.gwgroupid
  SET lb.enabled = r.enabled */;

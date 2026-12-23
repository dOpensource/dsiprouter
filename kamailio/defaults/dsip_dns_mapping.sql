DROP TABLE IF EXISTS `dsip_dns_mapping`;
/*!40101 SET @saved_cs_client     = @@character_set_client */;
/*!40101 SET character_set_client = utf8 */;
CREATE TABLE `dsip_dns_mapping` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `addr_id` INT UNSIGNED NOT NULL,
  `hostname` VARCHAR(253) NOT NULL,
  `addresses` TEXT NOT NULL,
  `refreshed` INT UNSIGNED NOT NULL DEFAULT 0,
  `revision` INT UNSIGNED NOT NULL DEFAULT 0,
  PRIMARY KEY (`id`),
  UNIQUE KEY (`addr_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8;
/*!40101 SET character_set_client = @saved_cs_client */;

import fcntl, io, json, re, requests, sys
from time import time
from sqlalchemy import exc as sql_exceptions
# make sure the generated source files are imported instead of the template ones
if sys.path[0] != '/etc/dsiprouter/gui':
    sys.path.insert(0, '/etc/dsiprouter/gui')
import settings
from shared import IO, debugException
from database import startSession, DummySession, Address, dSIPDNSMapping, Gateways, GatewayGroups, UAC
from modules.api.kamailio.functions import sendJsonRpcCmd
from util.networking import hostToIPs, isValidIP, safeUriToHost
from util.pyasync import mtexec

# seconds an IP address is kept after DNS stopped returning it
# round-robin DNS may only return some of the IP addresses at a time, removing them right away would drop calls
DNS_RETENTION = 86400
# mapping revisions the kamailio on this node has loaded, the file is locked while a refresh is running on this node
DNS_STATE_FILE = '/run/dsiprouter/dnsrefresh.json'


def getRefreshInterval():
    # the setting is missing in configs created by previous releases
    return getattr(settings, 'DNS_REFRESH_INTERVAL', 300)


def resolveCarrierHost(host):
    """
    Resolve the host of a carrier to all of its IP addresses

    :param host:    hostname or IP address
    :type host:     str
    :return:        IP addresses, empty if the host can not be resolved
    :rtype:         list
    """

    return hostToIPs(host, '' if settings.IPV6_ENABLED else '4')


def getFullMask(ip):
    return 128 if ':' in ip else 32


def getUacTags(gwgroup, name):
    """
    Get the tags that the address entry of the registration server of a carrier group can have\n
    Previous releases repeated the field name, and could drop the name, when the carrier group was updated
    """

    return [f'{prefix}-uac,gwgroup:{gwgroup}' for prefix in (f'name:{name}', f'name:name:{name}', 'name:name:')]


def getUacAddresses(db, gwgroup, name):
    """
    Get the address entries of the registration server of a carrier group, the first one is the primary entry
    """

    return db.query(Address).filter(
        Address.tag.in_(getUacTags(gwgroup, name)), Address.id.notin_(getGatewayHosts(db))
    ).order_by(Address.id).all()


def getGatewayHosts(db):
    """
    Get the hosts of the carriers by the id of their primary address entry
    """

    hosts = {}
    for gateway in db.query(Gateways.address, Gateways.description).filter(Gateways.type == settings.FLT_CARRIER):
        match = re.search(r'(?:^|,)addr_id:([0-9]+)(?:,|$)', gateway.description)
        if match is not None:
            hosts[int(match.group(1))] = safeUriToHost(gateway.address)
    return hosts


def getCarrierHosts(db):
    """
    Get the hostnames of the carriers and registration servers by the id of their primary address entry

    :param db:      DB session
    :type db:       Session
    :return:        hostname in lower case, None if an IP address is used instead
    :rtype:         dict
    """

    hosts = getGatewayHosts(db)
    uac_ids = {
        entry.tag: entry.id for entry in db.query(Address.id, Address.tag).filter(
            Address.grp == settings.FLT_CARRIER, Address.tag.contains('-uac,gwgroup:'), Address.id.notin_(hosts)
        ).order_by(Address.id.desc())
    }
    registrations = db.query(UAC.r_domain, GatewayGroups.id, GatewayGroups.description).join(
        GatewayGroups, GatewayGroups.id == UAC.l_uuid
    )
    for registration in registrations:
        match = re.search(r'(?:^|,)name:([^,]*)', registration.description)
        if match is None:
            continue
        address_ids = [uac_ids[tag] for tag in getUacTags(registration.id, match.group(1)) if tag in uac_ids]
        if len(address_ids) > 0:
            hosts[min(address_ids)] = safeUriToHost(registration.r_domain)

    return {k: None if v is None or isValidIP(v) else v.lower() for k, v in hosts.items()}


def getMappedEntries(db, mapping, tags=None):
    """
    Get the entries that were added for the additional IP addresses of a hostname\n
    The ids may be used by something else after a DB backup without the mappings is restored, those entries are skipped

    :param db:          DB session
    :type db:           Session
    :param mapping:     DNS mapping of the primary entry
    :type mapping:      dSIPDNSMapping
    :param tags:        tags the entries can have, None if the primary entry no longer exists
    :type tags:         list|None
    :return:            address entries without the primary entry
    :rtype:             list
    """

    address_ids = mapping.addressesToDict().keys() - {mapping.addr_id}
    if len(address_ids) == 0:
        return []

    address_ids -= getCarrierHosts(db).keys()
    if tags is None:
        for other in db.query(dSIPDNSMapping).filter(dSIPDNSMapping.id != mapping.id):
            address_ids -= other.addressesToDict().keys()

    entries = db.query(Address).filter(Address.id.in_(address_ids), Address.grp == settings.FLT_CARRIER)
    if tags is not None:
        entries = entries.filter(Address.tag.in_(tags))
    return entries.order_by(Address.id).all()


def updateMappedAddresses(db, Addr, mapping, ips, old_tag=None):
    """
    Update the address entries of a hostname to match the IP addresses it resolved to\n
    No entry is removed if the lookup failed, or if DNS did not return any IP address of the same version (IPv4 / IPv6)\n
    The caller must hold the lock on the primary entry and is responsible for committing the transaction

    :param db:          DB session
    :type db:           Session
    :param Addr:        primary address entry, the one referenced by the carrier
    :type Addr:         Address
    :param mapping:     DNS mapping of the primary entry
    :type mapping:      dSIPDNSMapping
    :param ips:         IP addresses the hostname resolved to
    :type ips:          list
    :param old_tag:     tag of the primary entry before the carrier was updated
    :type old_tag:      str|None
    :return:            whether the IP addresses changed
    :rtype:             bool
    """

    now = int(time())
    retention = max(DNS_RETENTION, 3 * getRefreshInterval())
    addresses = mapping.addressesToDict()
    entries = [Addr, *getMappedEntries(db, mapping, [Addr.tag, old_tag or Addr.tag])]

    # kamailio uses the same group and tag no matter which IP address the carrier sends from
    for entry in entries:
        entry.tag = Addr.tag

    if len(ips) == 0:
        return False

    current_ips = {entry.ip_addr for entry in entries}
    new_ips = [ip for ip in ips if ip not in current_ips]
    masks = {getFullMask(ip) for ip in ips}
    kept, expired = {}, []
    for entry in entries:
        if entry.ip_addr in ips:
            kept[entry.id] = 0
        elif not isValidIP(entry.ip_addr):
            expired.append(entry)
        elif getFullMask(entry.ip_addr) not in masks:
            kept[entry.id] = addresses[entry.id]
        else:
            missing_since = addresses[entry.id] or now
            if now - missing_since < retention:
                kept[entry.id] = missing_since
            else:
                expired.append(entry)
    changed = len(new_ips) > 0 or len(expired) > 0

    for entry in expired:
        if entry is not Addr:
            db.delete(entry)
    # the carrier references the primary entry, so it is given another IP address instead of being removed
    if Addr in expired:
        if len(new_ips) > 0:
            Addr.ip_addr = new_ips.pop(0)
        else:
            replaced = next(entry for entry in entries if entry.ip_addr in ips)
            Addr.ip_addr = replaced.ip_addr
            kept.pop(replaced.id)
            db.delete(replaced)
        Addr.mask = getFullMask(Addr.ip_addr)
        kept[Addr.id] = 0
    for ip in new_ips:
        entry = Address('', ip, getFullMask(ip), Addr.grp, port=Addr.port)
        entry.tag = Addr.tag
        db.add(entry)
        db.flush()
        kept[entry.id] = 0

    mapping.setAddresses(kept)
    return changed


def syncDnsAddresses(db, Addr, host, ips):
    """
    Set the host of an address entry when a carrier is added or updated\n
    An entry is added for each additional IP address a hostname resolved to\n
    If the hostname did not resolve it is stored as is, until the periodic refresh can resolve it\n
    The caller is responsible for committing the transaction

    :param db:      DB session
    :type db:       Session
    :param Addr:    address entry referenced by the carrier
    :type Addr:     Address
    :param host:    hostname or IP address of the carrier
    :type host:     str
    :param ips:     IP addresses from resolveCarrierHost()
    :type ips:      list
    :return:        None
    :rtype:         None
    """

    # the address entry is always locked before its mapping, otherwise this could deadlock with the periodic refresh
    with db.no_autoflush:
        old_tag = db.query(Address.tag).filter(Address.id == Addr.id).with_for_update().scalar()
    db.flush()
    db.refresh(Addr, with_for_update=True)
    mapping = db.query(dSIPDNSMapping).filter(dSIPDNSMapping.addr_id == Addr.id).with_for_update().first()

    if mapping is not None and mapping.hostname != host.lower():
        for entry in getMappedEntries(db, mapping, [Addr.tag, old_tag]):
            db.delete(entry)
        db.delete(mapping)
        db.flush()
        mapping = None

    if mapping is None:
        Addr.ip_addr = host
        Addr.mask = 128 if ':' in host else min(Addr.mask, 32)
        if isValidIP(host):
            return
        mapping = dSIPDNSMapping(Addr.id, host.lower())
        db.add(mapping)

    mapping.refreshed = int(time()) if len(ips) > 0 else 0
    updateMappedAddresses(db, Addr, mapping, ips, old_tag)


def deleteAddresses(db, address_ids):
    """
    Delete address entries along with the entries and mappings that were added for their hostnames\n
    The caller is responsible for committing the transaction

    :param db:              DB session
    :type db:               Session
    :param address_ids:     ids of the address entries
    :type address_ids:      list
    :return:                None
    :rtype:                 None
    """

    if len(address_ids) == 0:
        return

    # lock the entries first so the periodic refresh can not add to them while they are deleted
    tags = {
        row.id: row.tag for row in db.query(Address.id, Address.tag).filter(Address.id.in_(address_ids)).with_for_update()
    }
    mappings = db.query(dSIPDNSMapping).filter(dSIPDNSMapping.addr_id.in_(address_ids)).with_for_update().all()
    mapped_ids = [
        entry.id for mapping in mappings
        for entry in getMappedEntries(db, mapping, [tags[mapping.addr_id]] if mapping.addr_id in tags else None)
    ]

    db.query(Address).filter(Address.id.in_([*address_ids, *mapped_ids])).delete(synchronize_session=False)
    db.query(dSIPDNSMapping).filter(dSIPDNSMapping.addr_id.in_(address_ids)).delete(synchronize_session=False)


def deleteOldUacAddresses(db, Addr, uac_addresses):
    """
    Delete the address entries that previous releases left behind each time the carrier group was updated

    :param db:              DB session
    :type db:               Session
    :param Addr:            primary address entry of the registration server
    :type Addr:             Address
    :param uac_addresses:   address entries from getUacAddresses()
    :type uac_addresses:    list
    :return:                None
    :rtype:                 None
    """

    mapping = db.query(dSIPDNSMapping).filter(dSIPDNSMapping.addr_id == Addr.id).first()
    current_ids = mapping.addressesToDict() if mapping is not None else {Addr.id: 0}
    deleteAddresses(db, [entry.id for entry in uac_addresses if entry.id not in current_ids])


def updateMappings(db):
    """
    Make the mappings match the hostnames of the existing carriers\n
    A mapping can be missing (carriers created by previous releases) or outdated (the DB was changed or restored)
    """

    # a change that is still in progress may be rolled back, so only committed changes are looked at
    db.connection(execution_options={'isolation_level': 'READ COMMITTED'})

    hosts = getCarrierHosts(db)
    hostnames = {row.addr_id: row.hostname for row in db.query(dSIPDNSMapping.addr_id, dSIPDNSMapping.hostname)}
    existing_ids = {row.id for row in db.query(Address.id).filter(Address.id.in_(hostnames))}
    address_ids = [
        address_id for address_id in hosts.keys() | hostnames.keys()
        if hosts.get(address_id) != hostnames.get(address_id) or address_id in hostnames.keys() - existing_ids
    ]
    if len(address_ids) == 0:
        db.commit()
        return

    # the carriers may have been changed before the lock was acquired, so their hosts are looked up again
    entries = {Addr.id: Addr for Addr in db.query(Address).filter(Address.id.in_(address_ids)).with_for_update()}
    hosts = getCarrierHosts(db)
    for address_id in address_ids:
        Addr = entries.get(address_id)
        host = hosts.get(address_id) if Addr is not None else None
        mapping = db.query(dSIPDNSMapping).filter(dSIPDNSMapping.addr_id == address_id).with_for_update().first()

        if mapping is not None and mapping.hostname != host:
            # the primary entry is not deleted, it is still used by the carrier or by something else
            for entry in getMappedEntries(db, mapping, None if Addr is None else [Addr.tag]):
                db.delete(entry)
            db.delete(mapping)
            db.flush()
            mapping = None

        # a subnet was entered on purpose, the IP addresses from DNS would not cover it
        if mapping is None and host is not None and not (
            isValidIP(Addr.ip_addr) and Addr.mask != getFullMask(Addr.ip_addr)
        ):
            db.add(dSIPDNSMapping(address_id, host))
    db.commit()


def refreshMappings(db, interval):
    """
    Resolve the hostnames that are due and update their address entries\n
    The DB is not locked while waiting on DNS

    :param db:          DB session
    :type db:           Session
    :param interval:    seconds between lookups of the same hostname
    :type interval:     int
    :return:            None
    :rtype:             None
    """

    now = int(time())
    # the cronjob runs once a minute but not at the exact same second, without the margin a run could be skipped
    due = now - max(interval, 60) + 30

    rows = db.query(
        dSIPDNSMapping.id, dSIPDNSMapping.addr_id, dSIPDNSMapping.hostname
    ).filter(dSIPDNSMapping.refreshed <= due).all()
    claimed = {}
    for row in rows:
        # nodes in a cluster share the DB, a mapping is only refreshed by the first node to update its time
        try:
            updated = db.query(dSIPDNSMapping).filter(
                dSIPDNSMapping.id == row.id, dSIPDNSMapping.refreshed <= due
            ).update({'refreshed': now}, synchronize_session=False)
            db.commit()
            if updated:
                claimed.setdefault(row.hostname, []).append(row)
        except sql_exceptions.OperationalError:
            # in a multi-master cluster the commit fails if another node updated the time first
            db.rollback()

    answers = mtexec(resolveCarrierHost, [(hostname,) for hostname in claimed], workers=10)
    for (hostname, rows), ips in zip(claimed.items(), answers):
        if len(ips) == 0:
            IO.logwarn(f'could not resolve carrier hostname {hostname}, keeping its current IP addresses')
            continue

        for row in rows:
            try:
                Addr = db.query(Address).filter(Address.id == row.addr_id).with_for_update().first()
                mapping = db.query(dSIPDNSMapping).filter(dSIPDNSMapping.id == row.id).with_for_update().first()
                # the carrier may have been updated or deleted during the lookup
                if Addr is not None and mapping is not None and updateMappedAddresses(db, Addr, mapping, ips):
                    mapping.revision += 1
                db.commit()
            except sql_exceptions.SQLAlchemyError as ex:
                debugException(ex)
                db.rollback()


def reloadAddresses(db, state_file):
    """
    Reload the address table in the local kamailio if a refresh on any node changed it since the last reload

    :param db:              DB session
    :type db:               Session
    :param state_file:      revisions loaded by the local kamailio
    :type state_file:       file
    :return:                None
    :rtype:                 None
    """

    # the shared lock waits on changes that are not committed yet, kamailio would not load those
    revisions = {
        str(row.id): row.revision for row in db.query(dSIPDNSMapping.id, dSIPDNSMapping.revision).filter(
            dSIPDNSMapping.revision > 0
        ).with_for_update(read=True)
    }
    db.commit()

    state_file.seek(0)
    try:
        loaded = json.load(state_file)
    except ValueError:
        loaded = {}
    if revisions.items() <= loaded.items():
        return

    try:
        sendJsonRpcCmd('127.0.0.1', 'permissions.addressReload')
    except requests.exceptions.ConnectionError:
        # kamailio is not running, it loads the address table when it is started
        return

    state_file.seek(0)
    state_file.truncate()
    json.dump(revisions, state_file)


def refreshDnsAddresses():
    """
    Keep the address entries of carriers with a hostname up to date with DNS, executed periodically by a cronjob\n
    Every node reloads its own kamailio, even if another node made the change or the lookups are disabled on this node
    """

    db = DummySession()
    state_file = None

    try:
        try:
            state_file = open(DNS_STATE_FILE, 'a+')
            fcntl.flock(state_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except FileNotFoundError:
            # the directory is created when the service starts, without it the loaded revisions are not known
            # so the address table is reloaded on every run
            state_file = io.StringIO()
        except BlockingIOError:
            # the previous run is still waiting on DNS
            return

        db = startSession()

        interval = getRefreshInterval()
        if interval > 0:
            updateMappings(db)
            refreshMappings(db, interval)
        reloadAddresses(db, state_file)

    except Exception as ex:
        debugException(ex)
        db.rollback()
        db.flush()
    finally:
        db.close()
        if state_file is not None:
            state_file.close()

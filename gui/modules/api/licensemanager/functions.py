import sys

if sys.path[0] != '/etc/dsiprouter/gui':
    sys.path.insert(0, '/etc/dsiprouter/gui')

import contextlib, fcntl, hashlib, hmac, json, os, requests, time
from datetime import datetime, timedelta
from importlib import reload
from sqlalchemy import text
from database import DummySession, getDsipSettingsTableAsDict, startSession, updateDsipSettingsTable
from shared import IO, updateConfig
from util.ipc import STATE_SHMEM_NAME, getSharedMemoryDict, sendSyncSettingsSignal
from util.notifications import sendEmail
from util.pyasync import mpexec, thread
from modules.api.licensemanager.classes import (
    AES_CTR, LicenseInUseError, MachineIdentityError, WoocommerceLicense, getMachineBinding, getMachineId
)
from modules.api.licensemanager.notices import FEATURES, buildNotice
from sysloginit import initSyslogLogger
from werkzeug import exceptions as http_exceptions
import settings


# the settings that turn on a licensed feature and the value that turns it off again, by license tag
LICENSED_SETTINGS = {
    'DSIP_TRANSNEXUS': {
        'TRANSNEXUS_AUTHSERVICE_ENABLED': 0,
        'TRANSNEXUS_VERIFYSERVICE_ENABLED': 0,
    },
    'DSIP_STIRSHAKEN': {
        'STIR_SHAKEN_ENABLED': 0,
    },
}

# where the settings are found in the running configuration of Kamailio
KAMAILIO_SETTINGS = {
    'TRANSNEXUS_AUTHSERVICE_ENABLED': ('transnexus', 'authservice_enabled'),
    'TRANSNEXUS_VERIFYSERVICE_ENABLED': ('transnexus', 'verifyservice_enabled'),
    'STIR_SHAKEN_ENABLED': ('stir_shaken', 'stir_shaken_enabled'),
    # only in Kamailio, the feature is used when there are domains for it
    'MSTEAMS_ENABLED': ('server', 'msteams_enabled'),
}

# last known state of the licenses, the notices and the resets
# kept next to settings.py, which holds the licenses: it is owned by the dsiprouter user and survives a reboot
STATE_FILE = os.path.join(os.path.dirname(settings.__file__), 'license_state.json')

# how long a license is valid after the license server confirmed it: until the next daily check, which can take a while
VALID_PERIOD = timedelta(hours=25)
# time between the first daily check that fails and the enforcement
GRACE_PERIOD = timedelta(days=7)
# the daily check does not start at the same second every day
CHECK_TOLERANCE = timedelta(hours=1)
# time between two checks, the clock may be behind the license server by this much
CHECK_INTERVAL = timedelta(days=1)
# seconds before the GUI asks the license server again on its own
RETRY_INTERVAL = 60


# must be defined here or mpexec will fail to copy the func to child procs
def __getLicense(license):
    return WoocommerceLicense(key_combo=license, decrypt=True)

def quickLoadLicenses(keystore):
    # task for parallel processing (will send external requests on instantiation)

    return mpexec(__getLicense, ([x] for x in keystore.values()))

def licenseDictToStateDict(keystore):
    """
    Transform the license store into a lookup dict based on key

    :param keystore:    the key store
    :type keystore:     dict
    :return:            keys formatted as a status lookup dict
    :rtype:             dict
    """

    return {lc.license_key: lc for lc in quickLoadLicenses(keystore)}

def getLicenseStore():
    """
    Get the stored licenses, another process (GUI, CLI) may have changed them since the settings were loaded

    :return:    encrypted license keys by license id
    :rtype:     dict
    """

    if settings.LOAD_SETTINGS_FROM == 'db':
        try:
            return getDsipSettingsTableAsDict(settings.DSIP_ID)['DSIP_LICENSE_STORE']
        except Exception as ex:
            # settings.py is always updated as well
            IO.logwarn('could not read the licenses from the database, using settings.py: {}'.format(type(ex).__name__))
    return reload(settings).DSIP_LICENSE_STORE

def syncLicensesToGlobalState():
    """
    Refresh the licenses of the GUI, licenses that could be loaded are updated even if another one fails
    """

    licenses, failed = syncLoadableLicensesToGlobalState()
    restoreLicensedFeatures(recordLicenses(licenses, prune=True))
    if len(failed) > 0:
        raise http_exceptions.BadGateway('The license server could not confirm the license(s): {}'.format(
            ', '.join('#{} ({})'.format(license_id, error) for license_id, error in failed.items())
        ))

# must be defined here or mpexec will fail to copy the func to child procs
def __tryGetLicense(license_id, license, claim):
    try:
        lc = WoocommerceLicense(key_combo=license, decrypt=True)
        if claim:
            claimActivation(lc)
        # make sure the data can be parsed before acting on it
        lc.asDict()
        ', '.join(lc.tags)
        return license_id, lc, None
    except Exception as ex:
        # the text of a request exception contains the license key
        return license_id, None, type(ex).__name__

def claimActivation(license):
    """
    Get an activation for this machine, if it only has one of a previous release or lost its own and there is a free one
    """

    if not license.claimable:
        return
    try:
        getMachineBinding()
    except MachineIdentityError:
        return
    try:
        license.activateHere()
    except LicenseInUseError:
        # another machine was faster
        pass
    except requests.RequestException as ex:
        license.sync()
        # it is tried again, unless another machine was faster
        if license.claimable and not license.activated:
            raise
        IO.logwarn('could not activate the license #{} on this machine: {}'.format(license.id, type(ex).__name__))

def loadStoredLicenses(claim=False):
    """
    Load the stored licenses from the license server

    :param claim:   whether to get missing activations of this machine, see claimActivation()
    :type claim:    bool
    :return:    loaded licenses, name of the error by id for the licenses that failed to load
    :rtype:     tuple[list[WoocommerceLicense], dict]
    """

    results = mpexec(__tryGetLicense, [(*x, claim) for x in getLicenseStore().items()])
    return (
        [lc for _, lc, error in results if error is None],
        {str(license_id): error for license_id, _, error in results if error is not None}
    )

def syncLoadableLicensesToGlobalState(claim=False):
    """
    Refresh the licenses in the global state, a license that fails to load keeps its last known state
    The global state is not changed if no license could be loaded or the GUI is not running

    :param claim:   whether to get missing activations of this machine, see claimActivation()
    :type claim:    bool
    :return:    loaded licenses, name of the error by id for the licenses that failed to load
    :rtype:     tuple[list[WoocommerceLicense], dict]
    """

    loaded, failed = loadStoredLicenses(claim=claim)
    if len(loaded) > 0 or len(failed) == 0:
        try:
            state = getSharedMemoryDict(STATE_SHMEM_NAME)
            licenses = {str(lc.id): lc for lc in state['dsip_license_store'].values()}
            licenses.update((str(lc.id), lc) for lc in loaded)
            # another process may have added or removed licenses since they were loaded
            license_store = getLicenseStore()
            state['dsip_license_store'] = {
                lc.license_key: lc for license_id, lc in licenses.items() if license_id in license_store
            }
            state['license_server_unreachable'] = len(failed) > 0
        except Exception as ex:
            IO.logwarn('could not update the licenses of the running GUI: {}'.format(type(ex).__name__))
    return loaded, failed

def searchLicenses(license_key=None, key_combo=None, decrypt=False, license_tag=None, state_dict=None):
    """
    Search licenses from the global state

    :param license_key:     license key to lookup
    :type license_key:      str|None
    :param key_combo:       license key/machine ID to lookup
    :type key_combo:        str|None
    :param decrypt:         whether the key or key_combo provided needs decrypted
    :type decrypt:          bool
    :param license_tag:     license tag to lookup
    :type license_tag:      str|None
    :param state_dict:      the state dict to load the license from
    :type state_dict:       dict|None
    :return:                matching licenses
    :rtype:                 list[WoocommerceLicense]
    """

    if state_dict is None:
        state_dict = getSharedMemoryDict(STATE_SHMEM_NAME)['dsip_license_store']

    if license_key is not None:
        if key_combo is not None:
            raise ValueError('license_key and key_combo are mutually exclusive')

        if isinstance(license_key, str):
            if len(license_key) == 0:
                raise ValueError('license_key must not be empty')
            if decrypt:
                license_key = AES_CTR.decrypt(license_key)
        elif isinstance(license_key, bytes):
            if len(license_key) == 0:
                raise ValueError('license_key must not be empty')
            if decrypt:
                license_key = AES_CTR.decrypt(license_key)
            else:
                license_key = license_key.decode('utf-8')
        else:
            raise ValueError('license_key must be a string or byte string')

        try:
            return [state_dict[license_key]]
        except KeyError:
            return []

    if key_combo is not None:
        if isinstance(key_combo, str):
            if len(key_combo) == 0:
                raise ValueError('key_combo must not be empty')
            if decrypt:
                key_combo = AES_CTR.decrypt(key_combo.encode('utf-8'))
        elif isinstance(key_combo, bytes):
            if len(key_combo) == 0:
                raise ValueError('key_combo must not be empty')
            if decrypt:
                key_combo = AES_CTR.decrypt(key_combo)
            else:
                key_combo = key_combo.decode('utf-8')
        else:
            raise ValueError('key_combo must be a string or byte string')

        try:
            license_key = key_combo[:-WoocommerceLicense.MACHINE_ID_LEN]
        except IndexError:
            raise ValueError('key_combo is invalid')

        try:
            return [state_dict[license_key]]
        except KeyError:
            return []

    if license_tag is not None:
        return [
            lc for lc in state_dict.values() if license_tag in lc.tags
        ]

    return list(state_dict.values())


def getLicenseStatus(license_key=None, license_tag=None, state_dict=None):
    """
    Get license status directly or filtered by license tag

    :param tag: license tag to lookup
    :type tag:  str
    :return:    status of first license with that tag (valid licenses have priority)
    :rtype:     int


    :param license_key:     license key to lookup
    :type license_key:      str|None
    :param license_tag:     license tag to lookup
    :type license_tag:      str|None
    :param state_dict:      the state dict to load the license from
    :type state_dict:       dict|None
    :return:            status of first license with that tag (valid licenses have priority)
    :rtype:             int

    the license status corresponds to::

        0 == no license present
        1 == license present but not valid
        2 == license present but associated with another machine
        3 == license present and valid
    """
    if license_key is None and license_tag is not None:
        return getTagStatus(license_tag)

    res = searchLicenses(license_key=license_key, state_dict=state_dict)
    if len(res) == 0:
        return 0
    lic = next((lc for lc in res if lc.valid), None)
    if lic is not None:
        return 3
    lic = res[0]
    if not lic.machine_match or lic.moved:
        return 2
    if not lic.active:
        return 1
    raise Exception('could not determine status of license')

def getTagStatus(tag):
    """
    Get the status of a license tag from the last known state of the licenses, see getLicenseStatus()
    A license is also valid between the first daily check that fails and the enforcement
    """

    now = datetime.now()
    state = loadLicenseState()
    if not isTagLicensed(state, tag, now) and tag not in state['enforced'] and (
        tag not in state['grace'] or getGraceEnd(state, tag, now) is None
    ) and (tag in state['grace_tags'] or hasUnknownLicenses(state)):
        # the daily check did not run or the license server could not be reached when the GUI started
        now, state = refreshLicenseState(now)
        restoreLicensedFeatures(now)
    if isTagLicensed(state, tag, now) or getGraceEnd(state, tag, now) is not None:
        return 3
    records = [x for x in state['licenses'].values() if tag in x['tags']]
    if len(records) == 0:
        return 0
    return 1 if any(x['machine_match'] for x in records) else 2

def getLicenseWarnings():
    """
    Get the features that will be or were turned off

    :return:    name and effect of the features, what is wrong, the time they are turned off or None if they already were
    :rtype:     list[dict]
    """

    now = datetime.now()
    state = loadLicenseState()
    warnings = []
    for tag, feature in FEATURES.items():
        # not for features that are not used anymore after their license was removed
        if isTagLicensed(state, tag, now) or not (
            (tag in state['enforced'] and tag in state['grace_tags']) or isTagUsed(state, tag)
        ):
            continue
        enforced_at = getGraceEnd(state, tag, now)
        if enforced_at is not None and wasExpirationAnnounced(state, tag, now):
            # the next daily check turns it off
            enforced_at = datetime.combine(now.date() + timedelta(days=1), datetime.min.time())
        warnings.append({
            'tag': tag, 'name': feature['name'], 'effect': feature['effect'], 'time': enforced_at,
            'problem': findTagProblem(state, tag, now)[1]
        })
    return warnings

def addToLicenseStore(license, state_dict=None):
    if state_dict is None:
        state_dict = getSharedMemoryDict(STATE_SHMEM_NAME)['dsip_license_store']
    license_store = getLicenseStore()

    license_store[str(license.id)] = license.encrypt()
    state_dict[license.license_key] = license
    if settings.LOAD_SETTINGS_FROM == 'db':
        updateDsipSettingsTable({'DSIP_LICENSE_STORE': license_store})
    updateConfig(settings, {'DSIP_LICENSE_STORE': license_store}, hot_reload=True)
    restoreLicensedFeatures(recordLicenses([license]))

def removeFromLicenseStore(license, state_dict=None):
    if state_dict is None:
        state_dict = getSharedMemoryDict(STATE_SHMEM_NAME)['dsip_license_store']
    license_store = getLicenseStore()

    license_store.pop(str(license.id), None)
    state_dict.pop(license.license_key, None)
    if settings.LOAD_SETTINGS_FROM == 'db':
        updateDsipSettingsTable({'DSIP_LICENSE_STORE': license_store})
    updateConfig(settings, {'DSIP_LICENSE_STORE': license_store}, hot_reload=True)
    with updateLicenseState() as state:
        state['licenses'].pop(str(license.id), None)
        # there is no grace period for a license that was removed on purpose, the one of another license continues
        state['grace_tags'] = [
            tag for tag in state['grace_tags'] if tag not in license.tags or isTagLicensed(state, tag, datetime.now())
            or (tag in state['grace'] and any(tag in x['tags'] for x in state['licenses'].values()))
        ]

def bindLicensesToMachine(in_gui=False):
    """
    Store the hardware ID with the licenses that were stored by a previous release, it only stored the machine ID
    This is done once, features get a grace period if their license can not be confirmed at that time

    :param in_gui:  whether the calling process is the GUI
    :type in_gui:   bool
    :return:        None
    :rtype:         None
    """

    id_len = WoocommerceLicense.MACHINE_ID_LEN
    try:
        machine_id = getMachineId()
        license_store = getLicenseStore()
        license_keys = {}
        for license_id, key_combo in license_store.items():
            try:
                key_combo = AES_CTR.decrypt(key_combo)
            except Exception:
                # reported when it is loaded
                continue
            if key_combo[-id_len:] == machine_id:
                license_keys[license_id] = key_combo[:-id_len]
        if len(license_keys) == 0:
            return

        with updateLicenseState() as state:
            if state['last_check'] is None:
                state['last_check'] = datetime.now()
                state['grace_tags'] = sorted(FEATURES)

        binding = getMachineBinding()
        license_store.update((license_id, AES_CTR.encrypt(key + binding)) for license_id, key in license_keys.items())
        if settings.LOAD_SETTINGS_FROM == 'db':
            updateDsipSettingsTable({'DSIP_LICENSE_STORE': license_store})
        updateConfig(settings, {'DSIP_LICENSE_STORE': license_store}, hot_reload=True)
    except Exception as ex:
        IO.logerr('could not store the hardware ID with the licenses: {}'.format(str(ex)))
        return

    if not in_gui:
        try:
            sendSyncSettingsSignal()
        except Exception as ex:
            IO.logwarn('could not update the running GUI, the licenses are loaded when it starts: {}'.format(str(ex)))

def hasTeamsDomains():
    db = DummySession()
    try:
        db = startSession()
        return db.execute(
            text("SELECT id FROM domain_attrs WHERE name='pbx_type' AND value='3' LIMIT 1")
        ).first() is not None
    finally:
        db.close()

def hasUnknownLicenses(state):
    """
    Whether there are stored licenses that were never loaded, it is not known what they are for
    """

    return not state['licenses'].keys() >= settings.DSIP_LICENSE_STORE.keys()

def isTagUsed(state, tag):
    """
    Whether a feature is used on this server

    :param state:   last known state of the licenses
    :type state:    dict
    :param tag:     license tag of the feature
    :type tag:      str
    :rtype:         bool
    """

    if tag in LICENSED_SETTINGS:
        return len(getEnabledLicensedSettings([tag])) > 0
    if tag == 'DSIP_MSTEAMS':
        try:
            return hasTeamsDomains()
        except Exception as ex:
            IO.logerr('could not look up the Microsoft Teams domains: {}'.format(type(ex).__name__))
    # there is nothing to turn on, it is used if there was a license for it or that is not known
    return tag in state['grace_tags'] and (
        any(tag in x['tags'] for x in state['licenses'].values()) or hasUnknownLicenses(state)
    )

def getEnabledLicensedSettings(tags):
    """
    Get the settings unlocked by the license tags that are turned on

    :param tags:    license tags to lookup
    :type tags:     list|tuple
    :return:        names of the settings and the value that turns them off
    :rtype:         dict
    """

    return {
        name: disabled for tag in tags for name, disabled in LICENSED_SETTINGS.get(tag, {}).items()
        if getattr(settings, name, disabled) != disabled
    }

def signLicenseState(state):
    """
    Sign the saved state, a state that was edited is not accepted

    :param state:   state as saved
    :type state:    str
    :return:        signature
    :rtype:         str
    """

    with open(settings.DSIP_PRIV_KEY, 'rb') as fp:
        key = fp.read()
    return hmac.new(key, state.encode('utf-8'), hashlib.sha256).hexdigest()

def loadLicenseState():
    """
    Load the last known state of the licenses, the notices and the resets

    A state that is missing or not accepted is the same as no license ever verified on this machine
    There is only a grace period for licenses that were verified

    :return:    see below
    :rtype:     dict

    the state contains::
        licenses        ==  last response of the license server and the last warning sent, by license id
                            error is the name of the error if the last check could not confirm the license
        last_check      ==  time of the last response of the license server, the clock can not be set back before it
        grace_tags      ==  license tags that had a valid license, they get a grace period when it is lost
        grace           ==  start of the grace period and the days before the enforcement of the last warning, by license tag
                            kept until there is a valid license, there is only one grace period
        withheld        ==  license tags of features that are used but turned off in Kamailio
        enforced        ==  license tags of features that were turned off and the notice about it was created
        restored        ==  license tags that have a valid license again after a warning, the notice was not created yet
        pending_resets  ==  license tags whose settings still have to be reset
        unsent_notices  ==  notices of a reset still to be emailed
    """

    def toDatetime(value):
        return None if value is None else datetime.fromisoformat(value)

    try:
        with open(STATE_FILE, 'r') as fp:
            saved = json.load(fp)
        if not hmac.compare_digest(saved['signature'], signLicenseState(saved['state'])):
            raise ValueError('the signature is not valid')
        state = json.loads(saved['state'])
        return {
            'licenses': {
                license_id: dict(
                    record, expires=toDatetime(record['expires']), verified=toDatetime(record['verified'])
                ) for license_id, record in state['licenses'].items()
            },
            'last_check': toDatetime(state['last_check']),
            'grace_tags': state['grace_tags'],
            'grace': {
                tag: dict(grace, start=toDatetime(grace['start'])) for tag, grace in state['grace'].items()
            },
            'withheld': state['withheld'],
            'enforced': state['enforced'],
            'restored': state['restored'],
            'pending_resets': state['pending_resets'],
            # subject and text
            'unsent_notices': [list(notice) for notice in state['unsent_notices']],
        }
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as ex:
        IO.logerr('could not load {}, starting over: {}'.format(STATE_FILE, str(ex)))
    return {
        'licenses': {}, 'last_check': None, 'grace_tags': [], 'grace': {}, 'withheld': [], 'enforced': [], 'restored': [],
        'pending_resets': [], 'unsent_notices': []
    }

@contextlib.contextmanager
def updateLicenseState():
    """
    Change the last known state of the licenses, the GUI and the daily check may do so at the same time

    :return:    the current state, saved when the context is left
    :rtype:     contextlib.AbstractContextManager[dict]
    """

    lock = os.open(os.path.dirname(STATE_FILE), os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = loadLicenseState()
        yield state
        try:
            saved = json.dumps(state, default=datetime.isoformat)
            # replaced in one step, a run that is interrupted does not leave a corrupt file
            with open(STATE_FILE + '.tmp', 'w', opener=lambda path, flags: os.open(path, flags, 0o600)) as fp:
                json.dump({'state': saved, 'signature': signLicenseState(saved)}, fp)
            os.replace(STATE_FILE + '.tmp', STATE_FILE)
        except OSError as ex:
            IO.logerr('could not save {}: {}'.format(STATE_FILE, str(ex)))
    finally:
        os.close(lock)

def recordLicenses(licenses, failed=None, prune=False, daily=False):
    """
    Save what the license server returned and start the grace period of the tags that lost their license

    :param licenses:    licenses that were just loaded or activated
    :type licenses:     Iterable[WoocommerceLicense]
    :param failed:      name of the error by id of the licenses that could not be confirmed, they are not valid until they are
    :type failed:       dict|None
    :param prune:       whether to remove the state of licenses that are not stored anymore
    :type prune:        bool
    :param daily:       whether this is the daily check, only it starts the grace period of licenses that were not loaded
    :type daily:        bool
    :return:            time of the check, from the license server if it responded
    :rtype:             datetime
    """

    global last_refresh

    records, times = {}, []
    for lc in licenses:
        try:
            records[str(lc.id)] = {
                'tags': [str(tag) for tag in lc.tags], 'expires': lc.expires, 'activated': lc.activated,
                'machine_match': lc.machine_match and not lc.moved, 'verified': lc.server_time, 'warned_days': None,
                'error': None,
            }
            times.append(lc.server_time)
        except Exception as ex:
            IO.logerr('unexpected data for the license {}: {}'.format(lc.id, type(ex).__name__))
    now = max(times, default=None) or datetime.now()

    if len(times) > 0:
        last_refresh = (time.monotonic(), now)

    with updateLicenseState() as state:
        # the grace period starts with the first daily check that was due, checks that were skipped do not extend it
        latest_start = (state['last_check'] or now) + CHECK_INTERVAL

        for license_id, record in records.items():
            last = state['licenses'].get(license_id)
            # a renewed license starts over
            if last is not None and last['expires'] == record['expires']:
                record['warned_days'] = last['warned_days']
            state['licenses'][license_id] = record
        for license_id, error in (failed or {}).items():
            if license_id in state['licenses']:
                state['licenses'][license_id]['error'] = error
        if prune:
            try:
                # read now, another process may have changed it since the licenses were loaded
                license_store = getLicenseStore()
                state['licenses'] = {k: v for k, v in state['licenses'].items() if k in license_store}
            except Exception as ex:
                IO.logwarn('could not read the stored licenses: {}'.format(type(ex).__name__))
        # the local clock may be wrong
        if len(times) > 0:
            state['last_check'] = now

        for tag in FEATURES:
            if isTagLicensed(state, tag, now):
                grace = state['grace'].pop(tag, None)
                if tag in state['enforced'] or (grace is not None and grace['notified'] is not None):
                    state['restored'] = sorted({tag, *state['restored']})
                    state['enforced'] = [x for x in state['enforced'] if x != tag]
                state['grace_tags'] = sorted({tag, *state['grace_tags']})
            elif tag in state['grace_tags'] and not hasUnknownLicenses(state) and not (
                any(tag in x['tags'] for x in state['licenses'].values()) or isTagUsed(state, tag)
            ):
                # there is no license for it and the feature is not used
                state['grace_tags'].remove(tag)
                state['grace'].pop(tag, None)
            elif tag in state['grace_tags']:
                # a copied machine may come from an old backup, it starts when the license server sees it the first time
                copied = any(tag in x['tags'] and not x['machine_match'] for x in records.values())
                if tag not in state['grace'] and (daily or any(tag in x['tags'] for x in records.values())):
                    state['grace'][tag] = {'start': now if copied else min(latest_start, now), 'notified': None}
    return now

def isClockBehind(state, now):
    return state['last_check'] is not None and now < state['last_check'] - CHECK_INTERVAL

def getLicenseProblem(state, record, now):
    """
    Describe why a license is not valid

    :param state:   last known state of the licenses
    :type state:    dict
    :param record:  license in the state
    :type record:   dict
    :param now:     time of the check
    :type now:      datetime
    :return:        key in notices.PROBLEMS, None if the license is valid
    :rtype:         str|None
    """

    if record['expires'] <= now:
        return 'expired'
    if not record['machine_match']:
        return 'machine'
    if not record['activated']:
        return 'inactive'
    if record['error'] == MachineIdentityError.__name__:
        return 'hardware'
    if isClockBehind(state, now):
        return 'clock'
    if record['error'] is not None or now - record['verified'] > VALID_PERIOD:
        return 'unverified'
    return None

def findTagProblem(state, tag, now):
    """
    Get what is wrong with the license of a tag without a valid license

    :return:    id of the license that expires last or None, key in notices.PROBLEMS
    :rtype:     tuple[str|None, str]
    """

    records = {license_id: x for license_id, x in state['licenses'].items() if tag in x['tags']}
    if len(records) == 0:
        return None, 'missing'
    license_id = max(records, key=lambda x: records[x]['expires'])
    return license_id, getLicenseProblem(state, records[license_id], now)

def wasExpirationAnnounced(state, tag, now):
    """
    Whether the license of a tag expired after a warning, the features are turned off without another one
    It may have been renewed if the license server did not confirm that
    """

    license_id, problem = findTagProblem(state, tag, now)
    return problem == 'expired' and state['licenses'][license_id]['warned_days'] is not None and all(
        x['error'] is None for x in state['licenses'].values() if tag in x['tags']
    )

def isTagLicensed(state, tag, now):
    return any(
        getLicenseProblem(state, record, now) is None for record in state['licenses'].values() if tag in record['tags']
    )

def getGraceEnd(state, tag, now, tolerance=timedelta(0)):
    """
    Get the end of the grace period of a license tag

    :param state:       last known state of the licenses
    :type state:        dict
    :param tag:         license tag without a valid license
    :type tag:          str
    :param now:         time of the check
    :type now:          datetime
    :param tolerance:   the grace period is already over when less time is left
    :type tolerance:    timedelta
    :return:            end of the grace period, None if there is none or it is over
    :rtype:             datetime|None
    """

    if tag in state['enforced'] or tag not in state['grace_tags'] or isClockBehind(state, now):
        return None
    if tag in state['grace']:
        start = state['grace'][tag]['start']
    else:
        # it is started by the next daily check
        start = min(now, (state['last_check'] or now) + CHECK_INTERVAL)
    grace_end = start + GRACE_PERIOD
    return grace_end if now < grace_end - tolerance else None

def refreshLicenseState(now):
    """
    Ask the license server for the current state of the licenses, but not again right after the last time

    :param now:     current time, used if the license server is not asked
    :type now:      datetime
    :return:        time of the check, last known state of the licenses
    :rtype:         tuple[datetime, dict]
    """

    global last_refresh

    if last_refresh is None or time.monotonic() - last_refresh[0] > RETRY_INTERVAL:
        try:
            licenses, _ = syncLoadableLicensesToGlobalState()
        except Exception as ex:
            # the text of a request exception contains the license key
            IO.logwarn('could not check the licenses: {}'.format(type(ex).__name__))
            licenses = []
        # the ones that failed to load are valid until the daily check, it tries more than once
        last_refresh = (time.monotonic(), recordLicenses(licenses, prune=True))
    # the local clock may be wrong
    now = last_refresh[1] + timedelta(seconds=time.monotonic() - last_refresh[0])
    return now, loadLicenseState()

# when this process asked the license server the last time: monotonic clock, time of the license server
last_refresh = None

def sendToKamailio(values):
    """
    Change licensed settings in the running Kamailio, nothing else is reloaded

    :param values:  names of the settings and their value
    :type values:   dict
    :return:        whether all settings were changed
    :rtype:         bool
    """

    # imported here, the module uses this one
    from modules.api.kamailio.functions import sendJsonRpcCmd

    try:
        for name, value in values.items():
            sendJsonRpcCmd('127.0.0.1', 'cfg.sets', [*KAMAILIO_SETTINGS[name], str(value)], timeout=5)
        return True
    except Exception as ex:
        IO.logwarn('could not change the settings in kamailio, a reload is required: {}'.format(str(ex)))
        return False

def restoreLicensedFeatures(now):
    """
    Turn on features in the running Kamailio that were withheld and are licensed again

    :param now:     time of the check
    :type now:      datetime
    :return:        None
    :rtype:         None
    """

    if len(loadLicenseState()['withheld']) == 0:
        return
    with updateLicenseState() as state:
        tags = [tag for tag in state['withheld'] if isTagLicensed(state, tag, now)]
        state['withheld'] = [tag for tag in state['withheld'] if tag not in tags]

    values = {name: getattr(settings, name) for name in getEnabledLicensedSettings(tags)}
    if 'DSIP_MSTEAMS' in tags:
        values['MSTEAMS_ENABLED'] = 1
    if len(values) == 0:
        return
    IO.logwarn('settings are licensed again and sent to kamailio: {}'.format(', '.join(sorted(values))))
    if not sendToKamailio(values):
        requireKamailioReload()

def requireKamailioReload():
    try:
        getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True
    except Exception as ex:
        IO.logwarn('could not update the running GUI: {}'.format(type(ex).__name__))

def reapplyEnforcement():
    """
    Microsoft Teams is turned on when Kamailio starts, turn it off again if it is not licensed
    Features that are only off because the license server could not be reached after a restart are turned on again
    """

    state = loadLicenseState()
    if not set(state['withheld']).intersection(state['grace_tags']).issubset(state['enforced']):
        now, _ = refreshLicenseState(datetime.now())
        restoreLicensedFeatures(now)
        state = loadLicenseState()
    if 'DSIP_MSTEAMS' in state['withheld']:
        sendToKamailio({'MSTEAMS_ENABLED': 0})

def getDisabledValues(tags):
    """
    Get what turns off the features of license tags in Kamailio
    """

    values = getEnabledLicensedSettings(tags)
    if 'DSIP_MSTEAMS' in tags:
        values['MSTEAMS_ENABLED'] = 0
    return values

def getLicensedSettings():
    """
    Get the values of the licensed settings that may be sent to Kamailio

    The last known state is used, the license server is only asked if a setting that is turned on has no valid license

    :return:    names of the settings and their value, the value that turns them off if they are not licensed
    :rtype:     dict
    """

    values = {
        name: getattr(settings, name, disabled) for names in LICENSED_SETTINGS.values() for name, disabled in names.items()
    }
    values['MSTEAMS_ENABLED'] = 1

    now = datetime.now()
    state = loadLicenseState()
    tags = [tag for tag in (*LICENSED_SETTINGS, 'DSIP_MSTEAMS') if isTagUsed(state, tag)]
    if not all(isTagLicensed(state, tag, now) for tag in tags):
        now, state = refreshLicenseState(now)

    withheld = [tag for tag in tags if not isTagLicensed(state, tag, now) and getGraceEnd(state, tag, now) is None]
    if len(withheld) > 0:
        updates = getDisabledValues(withheld)
        values.update(updates)
        IO.logwarn('settings without a valid license are not sent to kamailio: {}'.format(', '.join(sorted(updates))))
    if withheld != state['withheld']:
        with updateLicenseState() as state:
            state['withheld'] = withheld
    return values

def updatePendingResets(add=(), remove=()):
    """
    Change the tags of removed licenses whose settings still have to be reset, the daily check finishes them

    :param add:     tags to add
    :type add:      list|tuple
    :param remove:  tags to remove
    :type remove:   list|tuple
    :return:        None
    :rtype:         None
    """

    with updateLicenseState() as state:
        state['pending_resets'] = sorted(set(state['pending_resets']).union(add).difference(remove))

def sendLicenseNotice(subject, message):
    """
    Log a notice about a license and email it to the addresses in DSIP_LICENSE_EMAIL

    :param subject:     subject of the email
    :type subject:      str
    :param message:     text of the notice
    :type message:      str
    :return:            False if the email could not be sent, True otherwise
    :rtype:             bool
    """

    IO.logwarn(message)

    recipients = [x.strip() for x in str(getattr(settings, 'DSIP_LICENSE_EMAIL', '')).split(',') if x.strip()]
    if len(recipients) == 0:
        return True
    # wait for the result, the process may exit afterwards
    return sendEmail.__wrapped__(recipients, message, subject=subject)

def sendQueuedNotice(notice):
    """
    Send a notice from the list of unsent notices, it stays in the list if the email could not be sent

    :param notice:      subject and text of the notice
    :type notice:       list
    :return:            None
    :rtype:             None
    """

    if sendLicenseNotice(*notice):
        with updateLicenseState() as state:
            if notice in state['unsent_notices']:
                state['unsent_notices'].remove(notice)

def enforceLicenses(problems, in_gui=False):
    """
    Turn off features without a valid license and send a notice, the configuration of the features is kept

    :param problems:    by key in notices.PROBLEMS: license tags of the features and the id of their license or None
    :type problems:     dict[str, dict]
    :param in_gui:      whether the calling process is the GUI
    :type in_gui:       bool
    :return:            whether the features were turned off
    :rtype:             bool
    """

    tags = [tag for names in problems.values() for tag in names]
    updates = getEnabledLicensedSettings(tags)
    # looked up before settings.py is changed
    values = getDisabledValues(tags)

    failed = []
    if len(updates) > 0:
        updateConfig(settings, updates, hot_reload=True)
        failed = [name for name, disabled in updates.items() if getattr(settings, name) != disabled]
    if len(failed) > 0:
        IO.logerr('could not disable the settings that are no longer licensed in {}: {}'.format(
            settings.__file__, ', '.join(sorted(failed))
        ))

    if len(values) > 0 and not sendToKamailio(values):
        requireKamailioReload()
    # the GUI has its own copy of the settings
    if len(updates) > 0 and not in_gui:
        try:
            sendSyncSettingsSignal()
        except Exception as ex:
            IO.logwarn('could not update the running GUI, the settings are loaded when it starts: {}'.format(str(ex)))

    notices = []
    with updateLicenseState() as state:
        turned_off = set(updates).difference(failed)
        for problem, names in problems.items():
            # a setting that was turned on by hand is reported again
            changed = {
                tag: license_id for tag, license_id in names.items()
                if tag not in state['enforced'] or not LICENSED_SETTINGS.get(tag, {}).keys().isdisjoint(turned_off)
            }
            if len(changed) > 0:
                notices.append([
                    'dSIPRouter: features turned off, no valid license',
                    buildNotice(
                        problem, changed, {x: state['licenses'].get(x) for x in changed.values() if x is not None}, enforced=True
                    )
                ])
        state['enforced'] = sorted({*state['enforced'], *tags})
        # still turned on in settings.py or not a setting, they are sent again when they are licensed
        state['withheld'] = sorted({*state['withheld'], *(
            tag for tag in tags
            if tag == 'DSIP_MSTEAMS' or not LICENSED_SETTINGS.get(tag, {}).keys().isdisjoint(failed)
        )})
        state['unsent_notices'].extend(notices)
    for notice in notices:
        if in_gui:
            thread(sendQueuedNotice)(notice)
        else:
            sendQueuedNotice(notice)
    return len(failed) == 0

def resetUnlicensedSettings(tags, state_dict=None, in_gui=False):
    """
    Turn off the settings unlocked by licenses that were removed, unless another valid license unlocks them
    If the state of the remaining licenses is not known the settings are left alone until the daily check knows it

    :param tags:        tags of the removed licenses
    :type tags:         list|tuple|set
    :param state_dict:  the state dict to load the remaining licenses from
    :type state_dict:   dict|None
    :param in_gui:      whether the calling process is the GUI
    :type in_gui:       bool
    :return:            whether any settings were turned off
    :rtype:             bool
    """

    state = loadLicenseState()
    # the grace period of another license continues
    tags = [
        tag for tag in tags if tag in (*LICENSED_SETTINGS, 'DSIP_MSTEAMS') and isTagUsed(state, tag)
        and not (tag in state['grace_tags'] and tag in state['grace'])
    ]
    if len(tags) == 0:
        return False
    updatePendingResets(add=tags)

    licensed_tags, error = set(), None
    try:
        if state_dict is None:
            state_dict = getSharedMemoryDict(STATE_SHMEM_NAME)['dsip_license_store']
        remaining = list(state_dict.values())

        # licenses are missing from the state when the license server was unreachable on startup
        if not {str(lc.id) for lc in remaining}.issuperset(settings.DSIP_LICENSE_STORE):
            raise ValueError('not all licenses are loaded')

        for lc in remaining:
            if not set(tags).isdisjoint(lc.tags):
                # it may have been renewed since the state was loaded
                if not lc.valid:
                    lc.sync()
                if lc.valid:
                    licensed_tags.update(lc.tags)
    except Exception as ex:
        error = ex

    # requests to the license server are logged with the license key in the URL, only setup logging after them
    if not in_gui:
        initSyslogLogger()

    if error is not None:
        # the text of a request exception contains the license key as well
        IO.logwarn('could not determine the state of the remaining licenses ({}), left enabled until the daily check: {}'.format(
            type(error).__name__, ', '.join(sorted(tags))
        ))
        return False

    unlicensed_tags = [tag for tag in tags if tag not in licensed_tags]
    if len(unlicensed_tags) > 0 and not enforceLicenses({'missing': dict.fromkeys(unlicensed_tags)}, in_gui=in_gui):
        return False
    updatePendingResets(remove=tags)
    return len(unlicensed_tags) > 0

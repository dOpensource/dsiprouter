import sys

if sys.path[0] != '/etc/dsiprouter/gui':
    sys.path.insert(0, '/etc/dsiprouter/gui')

import contextlib, fcntl, hashlib, hmac, json, os, socket, time
from datetime import datetime, timedelta
from importlib import reload
from database import getDsipSettingsTableAsDict, updateDsipSettingsTable
from shared import IO, updateConfig
from util.ipc import STATE_SHMEM_NAME, getSharedMemoryDict, sendSyncSettingsSignal
from util.notifications import sendEmail
from util.pyasync import mpexec, thread
from modules.api.licensemanager.classes import WoocommerceLicense, AES_CTR
from sysloginit import initSyslogLogger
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
}

# last known state of the licenses, the notices and the resets
# kept next to settings.py, which holds the licenses: it is owned by the dsiprouter user and survives a reboot
STATE_FILE = os.path.join(os.path.dirname(settings.__file__), 'license_state.json')

# how long a license is valid after the license server confirmed it, when it can not be checked again
OFFLINE_PERIOD = timedelta(days=7)
# time between the notice and the reset for settings that lost their license without a warning
GRACE_PERIOD = timedelta(days=7)
# time between two checks, the clock may be behind the license server by this much
CHECK_INTERVAL = timedelta(days=1)
# seconds before a reload of Kamailio asks the license server again after it could not be reached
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
        return getDsipSettingsTableAsDict(settings.DSIP_ID)['DSIP_LICENSE_STORE']
    return reload(settings).DSIP_LICENSE_STORE

def syncLicensesToGlobalState():
    state = getSharedMemoryDict(STATE_SHMEM_NAME)
    license_store = getLicenseStore()
    licenses = licenseDictToStateDict(license_store)
    state['dsip_license_store'] = licenses
    state['license_server_unreachable'] = False
    sendWithheldSettings(recordLicenses(licenses.values(), prune=True))

# must be defined here or mpexec will fail to copy the func to child procs
def __tryGetLicense(license_id, license):
    try:
        lc = WoocommerceLicense(key_combo=license, decrypt=True)
        # make sure the data can be parsed before acting on it
        lc.asDict()
        ', '.join(lc.tags)
        return license_id, lc, None
    except Exception as ex:
        # the text of a request exception contains the license key
        return license_id, None, type(ex).__name__

def syncLoadableLicensesToGlobalState():
    """
    Refresh the licenses in the global state, a license that fails to load keeps its last known state
    The global state is not changed if no license could be loaded or the GUI is not running

    :return:    loaded licenses, name of the error by id for the licenses that failed to load
    :rtype:     tuple[list[WoocommerceLicense], dict]
    """

    results = mpexec(__tryGetLicense, getLicenseStore().items())
    loaded = [lc for _, lc, error in results if error is None]
    failed = {str(license_id): error for license_id, _, error in results if error is not None}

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
            state['license_server_unreachable'] = False
        except Exception as ex:
            IO.logwarn('could not update the licenses of the running GUI: {}'.format(type(ex).__name__))
    return loaded, failed

def getLicenseStatusFromStateDict(license_state, tag):
    """
    Get license status given the license state dict and a license tag

    :param license_state:   the license key store in global state
    :type license_state:    dict
    :param tag:             license tag to lookup
    :type tag:              str
    :return:                status of first license with that tag (valid licenses have priority)
    :rtype:                 int

    the license status corresponds to::
        -1  ==  an unknown error occurred looking up the status
        0   ==  no license present
        1   ==  license present but not active
        2   ==  license present but associated with another machine
        3   ==  license present and valid
    """

    res = [lc for lc in license_state.values() if tag in lc.tags]
    if len(res) == 0:
        return 0
    lic = next((lc for lc in res if lc.valid), None)
    if lic is not None:
        return 3
    lic = res[0]
    if not lic.machine_match:
        return 2
    if not lic.active:
        return 1
    return -1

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
    res = searchLicenses(license_key=license_key, license_tag=license_tag, state_dict=state_dict)
    if len(res) == 0:
        return 0
    lic = next((lc for lc in res if lc.valid), None)
    if lic is not None:
        return 3
    lic = res[0]
    if not lic.machine_match:
        return 2
    if not lic.active:
        return 1
    raise Exception('could not determine status of license')

def addToLicenseStore(license, state_dict=None):
    if state_dict is None:
        state_dict = getSharedMemoryDict(STATE_SHMEM_NAME)['dsip_license_store']
    license_store = getLicenseStore()

    license_store[str(license.id)] = license.encrypt()
    state_dict[license.license_key] = license
    if settings.LOAD_SETTINGS_FROM == 'db':
        updateDsipSettingsTable({'DSIP_LICENSE_STORE': license_store})
    updateConfig(settings, {'DSIP_LICENSE_STORE': license_store}, hot_reload=True)
    sendWithheldSettings(recordLicenses([license]))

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
        # there is no grace period for a license that was removed on purpose
        state['grace_tags'] = [
            tag for tag in state['grace_tags'] if tag not in license.tags or isTagLicensed(state, tag, datetime.now())
        ]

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
    Sign the saved state, a state from another machine or that was edited is not accepted

    :param state:   state as saved
    :type state:    str
    :return:        signature
    :rtype:         str
    """

    with open(settings.DSIP_PRIV_KEY, 'rb') as fp:
        key = fp.read()
    with open('/etc/machine-id', 'rb') as fp:
        key += fp.read(WoocommerceLicense.MACHINE_ID_LEN)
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
        last_check      ==  time of the last response of the license server, the clock can not be set back before it
        grace_tags      ==  license tags that had a valid license, they get a grace period when it is lost
        grace           ==  start of the grace period and whether the notice was sent, by license tag
                            kept until there is a valid license, there is only one grace period
        withheld        ==  license tags whose settings are turned on but were sent to Kamailio as disabled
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
            'pending_resets': state['pending_resets'],
            'unsent_notices': state['unsent_notices'],
        }
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as ex:
        IO.logerr('could not load {}, starting over: {}'.format(STATE_FILE, str(ex)))
    return {
        'licenses': {}, 'last_check': None, 'grace_tags': [], 'grace': {}, 'withheld': [], 'pending_resets': [],
        'unsent_notices': []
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

def recordLicenses(licenses, prune=False):
    """
    Save what the license server returned and start the grace period of the tags that lost their license

    :param licenses:    licenses that were just loaded or activated
    :type licenses:     Iterable[WoocommerceLicense]
    :param prune:       whether to remove the state of licenses that are not stored anymore
    :type prune:        bool
    :return:            time of the check, from the license server if it responded
    :rtype:             datetime
    """

    records, times = {}, []
    for lc in licenses:
        try:
            records[str(lc.id)] = {
                'tags': [str(tag) for tag in lc.tags], 'expires': lc.expires, 'activated': lc.activated,
                'machine_match': lc.machine_match, 'verified': lc.server_time, 'warned_days': None,
            }
            times.append(lc.server_time)
        except Exception as ex:
            IO.logerr('unexpected data for the license {}: {}'.format(lc.id, type(ex).__name__))
    now = max(times, default=None) or datetime.now()

    with updateLicenseState() as state:
        # the latest time a grace period can start, checks that were skipped do not move it
        latest_start = {
            tag: max([
                start for start in (
                    state['last_check'],
                    *(x['verified'] + OFFLINE_PERIOD for x in state['licenses'].values() if tag in x['tags'])
                ) if start is not None
            ], default=now) + CHECK_INTERVAL for tag in LICENSED_SETTINGS
        }

        for license_id, record in records.items():
            last = state['licenses'].get(license_id)
            # a renewed license starts over
            if last is not None and last['expires'] == record['expires']:
                record['warned_days'] = last['warned_days']
            state['licenses'][license_id] = record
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

        for tag in LICENSED_SETTINGS:
            if isTagLicensed(state, tag, now):
                state['grace'].pop(tag, None)
                state['grace_tags'] = sorted({tag, *state['grace_tags']})
            elif tag in state['grace_tags']:
                grace = state['grace'].setdefault(tag, {'start': latest_start[tag], 'notified': False})
                grace['start'] = min(grace['start'], now)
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
    :return:        reason, to be used after the name of the license, None if the license is valid
    :rtype:         str|None
    """

    if record['expires'] <= now:
        return 'expired on {}'.format(record['expires'])
    if not record['machine_match']:
        return 'is associated with another machine'
    if not record['activated']:
        return 'is not active'
    if isClockBehind(state, now) or now - record['verified'] > OFFLINE_PERIOD:
        return 'could not be verified since {}'.format(record['verified'].replace(microsecond=0))
    return None

def isTagLicensed(state, tag, now):
    return any(
        getLicenseProblem(state, record, now) is None for record in state['licenses'].values() if tag in record['tags']
    )

def getGraceEnd(state, tag, now):
    """
    Get the end of the grace period of a license tag

    :param state:   last known state of the licenses as saved, a grace period that could not be saved does not count
    :type state:    dict
    :param tag:     license tag without a valid license
    :type tag:      str
    :param now:     time of the check
    :type now:      datetime
    :return:        end of the grace period, None if there is none or it is over
    :rtype:         datetime|None
    """

    if tag not in state['grace_tags'] or tag not in state['grace'] or isClockBehind(state, now):
        return None
    grace_end = state['grace'][tag]['start'] + GRACE_PERIOD
    return grace_end if now < grace_end else None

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

def sendWithheldSettings(now):
    """
    Turn on settings in the running Kamailio that were withheld and are licensed again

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
    if len(values) == 0:
        return
    IO.logwarn('settings are licensed again and sent to kamailio: {}'.format(', '.join(sorted(values))))
    if not sendToKamailio(values):
        try:
            getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True
        except Exception as ex:
            IO.logwarn('could not update the running GUI: {}'.format(type(ex).__name__))

# time of the last reload that could not reach the license server
last_unreachable = None

def getLicensedSettings():
    """
    Get the values of the licensed settings that may be sent to Kamailio

    The last known state is used, the license server is only asked if a setting that is turned on has no valid license

    :return:    names of the settings and their value, the value that turns them off if they are not licensed
    :rtype:     dict
    """

    global last_unreachable

    values = {
        name: getattr(settings, name, disabled) for names in LICENSED_SETTINGS.values() for name, disabled in names.items()
    }
    tags = [tag for tag in LICENSED_SETTINGS if len(getEnabledLicensedSettings([tag])) > 0]

    now = datetime.now()
    state = loadLicenseState()
    if not all(isTagLicensed(state, tag, now) for tag in tags):
        licenses = []
        if last_unreachable is None or time.monotonic() - last_unreachable > RETRY_INTERVAL:
            try:
                licenses, failed = syncLoadableLicensesToGlobalState()
                last_unreachable = time.monotonic() if len(licenses) == 0 and len(failed) > 0 else None
            except Exception as ex:
                # the text of a request exception contains the license key
                IO.logwarn('could not check the licenses: {}'.format(type(ex).__name__))
        now = recordLicenses(licenses, prune=True)
        state = loadLicenseState()

    withheld = [tag for tag in tags if not isTagLicensed(state, tag, now) and getGraceEnd(state, tag, now) is None]
    if len(withheld) > 0:
        updates = getEnabledLicensedSettings(withheld)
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

def sendResetNotice(message):
    """
    Send a notice from the list of unsent notices, it stays in the list if the email could not be sent

    :param message:     text of the notice
    :type message:      str
    :return:            None
    :rtype:             None
    """

    if sendLicenseNotice('dSIPRouter licensed settings disabled', message):
        with updateLicenseState() as state:
            if message in state['unsent_notices']:
                state['unsent_notices'].remove(message)

def disableLicensedSettings(updates, in_gui=False):
    """
    Turn off settings that are no longer licensed, the configuration of the features is kept

    :param updates:     names of the settings and the value that turns them off
    :type updates:      dict
    :param in_gui:      whether the calling process is the GUI
    :type in_gui:       bool
    :return:            whether the settings were turned off
    :rtype:             bool
    """

    updateConfig(settings, updates, hot_reload=True)
    failed = [name for name, disabled in updates.items() if getattr(settings, name) != disabled]
    if len(failed) > 0:
        IO.logerr('could not disable the settings that are no longer licensed in {}: {}'.format(
            settings.__file__, ', '.join(sorted(failed))
        ))
        # they are still turned on in settings.py, send them again when they are licensed
        with updateLicenseState() as state:
            state['withheld'] = sorted({
                *state['withheld'], *(tag for tag, names in LICENSED_SETTINGS.items() if not names.keys().isdisjoint(failed))
            })

    applied = sendToKamailio(updates)
    try:
        if not applied:
            getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True
        # the GUI has its own copy of the settings
        if not in_gui:
            sendSyncSettingsSignal()
    except Exception as ex:
        IO.logwarn('could not update the running GUI, the settings are loaded when it starts: {}'.format(str(ex)))

    names = ', '.join(sorted(set(updates).difference(failed)))
    if len(names) == 0:
        return False
    message = (
        'The following settings were disabled on {} on {} because there is no valid license for them: {}. {}'
        'The configuration of the features was kept, they can be enabled again after a valid license was added.'
    ).format(
        socket.gethostname(), datetime.now().replace(microsecond=0), names,
        '' if applied else 'Reload Kamailio to apply the change. '
    )
    with updateLicenseState() as state:
        state['unsent_notices'].append(message)
    if in_gui:
        thread(sendResetNotice)(message)
    else:
        sendResetNotice(message)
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

    tags = [tag for tag in tags if len(getEnabledLicensedSettings([tag])) > 0]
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
            type(error).__name__, ', '.join(sorted(getEnabledLicensedSettings(tags)))
        ))
        return False

    updates = getEnabledLicensedSettings([tag for tag in tags if tag not in licensed_tags])
    if len(updates) > 0 and not disableLicensedSettings(updates, in_gui=in_gui):
        return False
    updatePendingResets(remove=tags)
    return len(updates) > 0

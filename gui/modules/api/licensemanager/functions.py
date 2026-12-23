import sys

if sys.path[0] != '/etc/dsiprouter/gui':
    sys.path.insert(0, '/etc/dsiprouter/gui')

import contextlib, fcntl, json, os, socket
from datetime import datetime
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

# state of the license notices and resets
# kept next to settings.py, which holds the licenses: it is owned by the dsiprouter user and survives a reboot
NOTICES_FILE = os.path.join(os.path.dirname(settings.__file__), 'license_notices.json')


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
    state['dsip_license_store'] = licenseDictToStateDict(getLicenseStore())
    state['license_server_unreachable'] = False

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
    Nothing is changed if no license could be loaded, the license server is then considered unreachable

    :return:    loaded licenses, licenses that failed by id: name of the error, last known tags or None
    :rtype:     tuple[list[WoocommerceLicense], dict]
    """

    state = getSharedMemoryDict(STATE_SHMEM_NAME)
    results = mpexec(__tryGetLicense, getLicenseStore().items())
    loaded = [lc for _, lc, error in results if error is None]
    known = {str(lc.id): lc for lc in state['dsip_license_store'].values()}
    failed = {
        license_id: (error, known[license_id].tags if license_id in known else None)
        for license_id, _, error in results if error is not None
    }

    if len(loaded) > 0 or len(failed) == 0:
        kept = [known[license_id] for license_id in failed if license_id in known]
        state['dsip_license_store'] = {lc.license_key: lc for lc in kept + loaded}
        state['license_server_unreachable'] = False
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

def removeFromLicenseStore(license, state_dict=None):
    if state_dict is None:
        state_dict = getSharedMemoryDict(STATE_SHMEM_NAME)['dsip_license_store']
    license_store = getLicenseStore()

    license_store.pop(str(license.id), None)
    state_dict.pop(license.license_key, None)
    if settings.LOAD_SETTINGS_FROM == 'db':
        updateDsipSettingsTable({'DSIP_LICENSE_STORE': license_store})
    updateConfig(settings, {'DSIP_LICENSE_STORE': license_store}, hot_reload=True)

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

def loadLicenseNotices():
    """
    Load the state of the license notices and resets

    A missing or corrupt file is the same as no notices sent, the settings of an invalid license are then
    only reset after another notice and the grace period

    :return:    notices by license id, tags whose settings still have to be reset, notices of a reset still to be emailed
    :rtype:     dict
    """

    try:
        with open(NOTICES_FILE, 'r') as fp:
            state = json.load(fp)
        return {
            'licenses': {
                license_id: {
                    'expires': datetime.fromisoformat(notice['expires']),
                    'warned_days': None if notice['warned_days'] is None else int(notice['warned_days']),
                    'grace_start': None if notice['grace_start'] is None else datetime.fromisoformat(notice['grace_start']),
                    'grace_notified': bool(notice['grace_notified']),
                } for license_id, notice in state['licenses'].items()
            },
            'pending_resets': [str(tag) for tag in state['pending_resets']],
            'unsent_notices': [str(message) for message in state['unsent_notices']],
        }
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as ex:
        IO.logerr('could not load {}, starting over: {}'.format(NOTICES_FILE, str(ex)))
    return {'licenses': {}, 'pending_resets': [], 'unsent_notices': []}

@contextlib.contextmanager
def updateLicenseNotices():
    """
    Change the state of the license notices and resets, the GUI and the daily check may do so at the same time

    :return:    the current state, saved when the context is left
    :rtype:     contextlib.AbstractContextManager[dict]
    """

    lock = os.open(os.path.dirname(NOTICES_FILE), os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = loadLicenseNotices()
        yield state
        try:
            # replaced in one step, a run that is interrupted does not leave a corrupt file
            with open(NOTICES_FILE + '.tmp', 'w', opener=lambda path, flags: os.open(path, flags, 0o600)) as fp:
                json.dump(state, fp, default=datetime.isoformat)
            os.replace(NOTICES_FILE + '.tmp', NOTICES_FILE)
        except OSError as ex:
            IO.logerr('could not save {}: {}'.format(NOTICES_FILE, str(ex)))
    finally:
        os.close(lock)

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

    with updateLicenseNotices() as state:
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
        with updateLicenseNotices() as state:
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

    names = ', '.join(sorted(updates))

    updateConfig(settings, updates, hot_reload=True)
    if any(getattr(settings, name) != disabled for name, disabled in updates.items()):
        IO.logerr('could not disable the settings that are no longer licensed: {}'.format(names))
        return False

    try:
        getSharedMemoryDict(STATE_SHMEM_NAME)['kam_reload_required'] = True
        # the GUI has its own copy of the settings
        if not in_gui:
            sendSyncSettingsSignal()
    except Exception as ex:
        IO.logwarn('could not update the running GUI, the settings are loaded when it starts: {}'.format(str(ex)))

    message = (
        'The following settings were disabled on {} on {} because there is no valid license for them: {}. '
        'Reload Kamailio to apply the change. The configuration of the features was kept, '
        'they can be enabled again after a valid license was added.'
    ).format(socket.gethostname(), datetime.now().replace(microsecond=0), names)
    with updateLicenseNotices() as state:
        state['unsent_notices'].append(message)
    if in_gui:
        thread(sendResetNotice)(message)
    else:
        sendResetNotice(message)
    return True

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

import sys

if sys.path[0] != '/etc/dsiprouter/gui':
    sys.path.insert(0, '/etc/dsiprouter/gui')

import socket
from database import updateDsipSettingsTable
from shared import IO, updateConfig
from util.ipc import STATE_SHMEM_NAME, getSharedMemoryDict, sendSyncSettingsSignal
from util.notifications import sendEmail
from util.pyasync import mpexec
from modules.api.licensemanager.classes import WoocommerceLicense, AES_CTR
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

def syncLicensesToGlobalState():
    state = getSharedMemoryDict(STATE_SHMEM_NAME)
    licenses = licenseDictToStateDict(settings.DSIP_LICENSE_STORE)
    state['dsip_license_store'] = licenses
    state['license_server_unreachable'] = False
    return licenses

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
    license_store = settings.DSIP_LICENSE_STORE

    license_store[str(license.id)] = license.encrypt()
    state_dict[license.license_key] = license
    if settings.LOAD_SETTINGS_FROM == 'db':
        updateDsipSettingsTable({'DSIP_LICENSE_STORE': license_store})
    updateConfig(settings, {'DSIP_LICENSE_STORE': license_store}, hot_reload=True)

def removeFromLicenseStore(license, state_dict=None):
    if state_dict is None:
        state_dict = getSharedMemoryDict(STATE_SHMEM_NAME)['dsip_license_store']
    license_store = settings.DSIP_LICENSE_STORE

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

def sendLicenseNotice(subject, message, wait=True):
    """
    Log a notice about a license and email it to the addresses in DSIP_LICENSE_EMAIL

    :param subject:     subject of the email
    :type subject:      str
    :param message:     text of the notice
    :type message:      str
    :param wait:        whether to wait for the email to be sent, required when the process exits afterwards
    :type wait:         bool
    :return:            False if waiting for the email and it could not be sent, True otherwise
    :rtype:             bool
    """

    IO.logwarn(message)

    recipients = [x.strip() for x in str(getattr(settings, 'DSIP_LICENSE_EMAIL', '')).split(',') if x.strip()]
    if len(recipients) == 0:
        return True
    if wait:
        return sendEmail.__wrapped__(recipients, message, subject=subject)
    sendEmail(recipients, message, subject=subject)
    return True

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

    sendLicenseNotice(
        'dSIPRouter licensed settings disabled',
        'The following settings were disabled on {} because there is no valid license for them: {}. '
        'Reload Kamailio to apply the change. The configuration of the features was kept, '
        'they can be enabled again after a valid license was added.'.format(socket.gethostname(), names),
        wait=not in_gui
    )
    return True

def resetUnlicensedSettings(tags, state_dict=None, in_gui=False):
    """
    Turn off the settings unlocked by a license that was removed, unless another valid license unlocks them
    The settings are left alone if the state of the remaining licenses is not known

    :param tags:        tags of the removed license
    :type tags:         list|tuple
    :param state_dict:  the state dict to load the remaining licenses from
    :type state_dict:   dict|None
    :param in_gui:      whether the calling process is the GUI
    :type in_gui:       bool
    :return:            whether any settings were turned off
    :rtype:             bool
    """

    enabled = getEnabledLicensedSettings(tags)
    if len(enabled) == 0:
        return False

    try:
        if state_dict is None:
            state_dict = getSharedMemoryDict(STATE_SHMEM_NAME)['dsip_license_store']
        remaining = list(state_dict.values())

        # licenses are missing from the state when the license server was unreachable on startup
        if not {str(lc.id) for lc in remaining}.issuperset(settings.DSIP_LICENSE_STORE):
            raise ValueError('not all licenses are loaded')

        licensed_tags = set()
        for lc in remaining:
            if not set(tags).isdisjoint(lc.tags):
                # it may have been renewed since the state was loaded
                if not lc.valid:
                    lc.sync()
                if lc.valid:
                    licensed_tags.update(lc.tags)
    except Exception as ex:
        # the text of a request exception contains the license key
        IO.logwarn('could not determine the state of the remaining licenses ({}), settings left enabled: {}'.format(
            type(ex).__name__, ', '.join(sorted(enabled))
        ))
        return False

    updates = getEnabledLicensedSettings([tag for tag in tags if tag not in licensed_tags])
    if len(updates) == 0:
        return False
    return disableLicensedSettings(updates, in_gui=in_gui)

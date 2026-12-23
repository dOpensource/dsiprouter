import sys

if sys.path[0] != '/etc/dsiprouter/gui':
    sys.path.insert(0, '/etc/dsiprouter/gui')

import json, math, os, socket
from datetime import datetime, timedelta
from shared import IO
from sysloginit import initSyslogLogger
from modules.api.licensemanager.functions import (
    LICENSED_SETTINGS, disableLicensedSettings, getEnabledLicensedSettings, sendLicenseNotice, syncLicensesToGlobalState
)
import settings


# days before a license expires that a warning is sent, in ascending order
WARNING_DAYS = (1, 7, 14, 30)
# time between the notice and the reset for a license that expired without a warning
GRACE_PERIOD = timedelta(days=7)
# kept next to settings.py, which holds the licenses: it is owned by the dsiprouter user and survives a reboot
NOTICES_FILE = os.path.join(os.path.dirname(settings.__file__), 'license_notices.json')


def loadLicenseNotices():
    """
    Load the notices that were sent for each license

    A missing or corrupt file is the same as no notices sent, the settings of an expired license are then
    only reset after another notice and the grace period

    :return:    notices by license id
    :rtype:     dict
    """

    try:
        with open(NOTICES_FILE, 'r') as fp:
            return {
                license_id: {
                    'expires': datetime.fromisoformat(notice['expires']),
                    'warned_days': None if notice['warned_days'] is None else int(notice['warned_days']),
                    'grace_start': None if notice['grace_start'] is None else datetime.fromisoformat(notice['grace_start']),
                    'grace_notified': bool(notice['grace_notified']),
                } for license_id, notice in json.load(fp).items()
            }
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as ex:
        IO.logerr('could not load {}, starting over: {}'.format(NOTICES_FILE, str(ex)))
        return {}


def saveLicenseNotices(notices):
    """
    Save the notices that were sent for each license

    :param notices:     notices by license id
    :type notices:      dict
    :return:            None
    :rtype:             None
    """

    try:
        # replaced in one step, a run that is interrupted does not leave a corrupt file
        with open(NOTICES_FILE + '.tmp', 'w') as fp:
            json.dump(notices, fp, default=datetime.isoformat)
        os.replace(NOTICES_FILE + '.tmp', NOTICES_FILE)
    except OSError as ex:
        IO.logerr('could not save {}: {}'.format(NOTICES_FILE, str(ex)))


def warnBeforeExpiration(lc, notice, now):
    """
    Send the warning that is due for a license, warnings of skipped runs are combined into one
    A warning that could not be sent is tried again on the next run

    :param lc:      license to check
    :type lc:       WoocommerceLicense
    :param notice:  notices sent for the license, updated in place
    :type notice:   dict
    :param now:     time of the check
    :type now:      datetime
    :return:        None
    :rtype:         None
    """

    remaining = lc.expires - now
    due = next((days for days in WARNING_DAYS if remaining <= timedelta(days=days)), None)
    if due is None or remaining <= timedelta(0):
        return
    if notice['warned_days'] is not None and notice['warned_days'] <= due:
        return

    message = 'The dSIPRouter license {} ({}) on {} expires in {} day(s), on {}.'.format(
        lc.id, ', '.join(lc.tags), socket.gethostname(), math.ceil(remaining / timedelta(days=1)), lc.expires
    )
    enabled = getEnabledLicensedSettings(lc.tags)
    if len(enabled) > 0:
        message += ' If it is not renewed and no other valid license covers them, these settings will be disabled: {}.'.format(
            ', '.join(sorted(enabled))
        )
    if sendLicenseNotice('dSIPRouter license is about to expire', message):
        notice['warned_days'] = due


def checkLicenses(licenses):
    """
    Warn about licenses that are about to expire and disable the settings of licenses that expired

    :param licenses:    all licenses of this node, with the current data from the license server
    :type licenses:     list[WoocommerceLicense]
    :return:            None
    :rtype:             None
    """

    now = datetime.now()
    saved_notices = loadLicenseNotices()
    notices = {}

    for lc in licenses:
        # perpetual license
        if lc.expires == datetime.max:
            continue
        notice = saved_notices.get(str(lc.id))
        # a renewed license starts over
        if notice is None or notice['expires'] != lc.expires:
            notice = {'expires': lc.expires, 'warned_days': None, 'grace_start': None, 'grace_notified': False}
        notices[str(lc.id)] = notice
        warnBeforeExpiration(lc, notice, now)

    # the settings that lost their license, by the license that expired last
    expired = {}
    for tag in LICENSED_SETTINGS:
        enabled = getEnabledLicensedSettings([tag])
        if len(enabled) == 0:
            continue
        matches = [lc for lc in licenses if tag in lc.tags]
        if any(lc.valid for lc in matches):
            continue
        last = max(matches, key=lambda lc: lc.expires, default=None)
        if last is None or last.expires > now:
            IO.logwarn('no valid license with tag {} but none expired either, settings left enabled: {}'.format(
                tag, ', '.join(sorted(enabled))
            ))
            continue
        expired.setdefault(str(last.id), (last, {}))[1].update(enabled)

    updates = {}
    for license_id, (lc, enabled) in expired.items():
        notice = notices[license_id]
        if notice['warned_days'] is None:
            if notice['grace_start'] is None:
                notice['grace_start'] = now
            grace_end = notice['grace_start'] + GRACE_PERIOD
            if now < grace_end:
                if not notice['grace_notified']:
                    notice['grace_notified'] = sendLicenseNotice(
                        'dSIPRouter license expired',
                        'The dSIPRouter license {} ({}) on {} expired on {}. '
                        'If it is not renewed by {} these settings will be disabled: {}.'.format(
                            lc.id, ', '.join(lc.tags), socket.gethostname(), lc.expires,
                            grace_end.replace(microsecond=0), ', '.join(sorted(enabled))
                        )
                    )
                continue
        updates.update(enabled)

    saveLicenseNotices(notices)
    if len(updates) > 0:
        disableLicensedSettings(updates)


def syncLicenses():
    """
    Refresh the licenses of the running GUI from the license server and check their expiration
    Nothing is checked if the current data of every license could not be retrieved

    :return:    whether the licenses were checked
    :rtype:     bool
    """

    licenses, error = [], None
    try:
        licenses = list(syncLicensesToGlobalState().values())
        # make sure the data of every license can be parsed before acting on any of it
        for lc in licenses:
            lc.asDict()
            ', '.join(lc.tags)
    except Exception as ex:
        error = ex

    # not called from the GUI, so logging is not setup yet
    # it is setup after the requests to the license server, they are logged with the license key in the URL
    initSyslogLogger()

    if error is not None:
        # the text of a request exception contains the license key as well
        IO.logerr('could not sync the licenses ({}), their expiration was not checked'.format(type(error).__name__))
        return False

    checkLicenses(licenses)
    return True

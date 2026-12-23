import sys

if sys.path[0] != '/etc/dsiprouter/gui':
    sys.path.insert(0, '/etc/dsiprouter/gui')

import random, time
from datetime import timedelta
from shared import IO
from sysloginit import initSyslogLogger
from modules.api.licensemanager.functions import (
    CHECK_TOLERANCE, bindLicensesToMachine, enforceLicenses, findTagProblem, getGraceEnd, getLicenseProblem, isTagLicensed, isTagUsed, loadLicenseState,
    recordLicenses, restoreLicensedFeatures, sendLicenseNotice, sendQueuedNotice, syncLoadableLicensesToGlobalState,
    updateLicenseState, updatePendingResets, wasExpirationAnnounced
)
from modules.api.licensemanager.notices import FEATURES, buildNotice, buildRestoredNotice, formatDays


# days before a license expires that a warning is sent, in ascending order
EXPIRATION_WARNING_DAYS = (1, 2, 7, 14, 30)
# days before features are turned off that a warning is sent, the first one is sent when the daily check fails the first time
ENFORCEMENT_WARNING_DAYS = (1, 2, 7)
# seconds before the licenses that could not be confirmed are checked again, a short outage is not reported
RETRY_DELAYS = (30, 120)


def getDueWarning(remaining, last_warning, warning_days):
    """
    Get the warning that is due, warnings of skipped runs are combined into one

    :param remaining:       time that is left
    :type remaining:        timedelta
    :param last_warning:    days of the last warning that was sent
    :type last_warning:     int|None
    :param warning_days:    days a warning is sent, in ascending order
    :type warning_days:     tuple
    :return:                days of the warning, None if no warning is due
    :rtype:                 int|None
    """

    due = next((days for days in warning_days if remaining <= timedelta(days=days)), None)
    return due if due is not None and (last_warning is None or last_warning > due) else None


def warnBeforeExpiration(license_id, record, now):
    """
    Send the warning that is due before a license expires
    A warning that could not be sent is tried again on the next run

    :param license_id:  id of the license
    :type license_id:   str
    :param record:      last known state of the license
    :type record:       dict
    :param now:         time of the check
    :type now:          datetime
    :return:            None
    :rtype:             None
    """

    remaining = record['expires'] - now
    due = getDueWarning(remaining, record['warned_days'], EXPIRATION_WARNING_DAYS)
    if due is None or remaining <= timedelta(0):
        return

    state = loadLicenseState()
    # features that another license covers for longer are not affected
    tags = [
        tag for tag in record['tags'] if tag in FEATURES and isTagUsed(state, tag) and not any(
            getLicenseProblem(state, x, now) is None
            for x in state['licenses'].values() if tag in x['tags'] and x['expires'] > record['expires']
        )
    ]
    if sendLicenseNotice(
        'dSIPRouter: license expires {}'.format(formatDays(remaining)),
        buildNotice('expiring', tags, {license_id: record}, enforced_at=record['expires'])
    ):
        # saved after each license, warnings are not repeated if a later one is interrupted
        with updateLicenseState() as state:
            if license_id in state['licenses']:
                state['licenses'][license_id]['warned_days'] = due


def checkLicenses(verified, failed, now):
    """
    Warn about licenses that are about to expire or could not be confirmed and turn off features without a valid license

    :param verified:    ids of the licenses that were loaded from the license server
    :type verified:     list[str]
    :param failed:      ids of the licenses that failed to load, their last known state is used
    :type failed:       list[str]
    :param now:         time of the check
    :type now:          datetime
    :return:            None
    :rtype:             None
    """

    state = loadLicenseState()
    for notice in state['unsent_notices']:
        sendQueuedNotice(notice)
    # it may have failed again since then
    restored = [tag for tag in state['restored'] if isTagLicensed(state, tag, now)]
    if len(state['restored']) > 0 and (len(restored) == 0 or sendLicenseNotice(
        'dSIPRouter: license confirmed', buildRestoredNotice(restored)
    )):
        with updateLicenseState() as state:
            state['restored'] = []
    for license_id in verified:
        if license_id in state['licenses']:
            warnBeforeExpiration(license_id, state['licenses'][license_id], now)

    finished_tags = []
    state = loadLicenseState()
    records = state['licenses']
    # the ones that were never loaded
    unknown_ids = [x for x in failed if x not in records]
    # license tags and licenses by what is wrong: features to turn off, features that get a warning
    problems, warnings = {}, {}
    for tag in FEATURES:
        if isTagLicensed(state, tag, now) or not isTagUsed(state, tag):
            finished_tags.append(tag)
            continue

        last, problem = findTagProblem(state, tag, now)
        if last is None and len(unknown_ids) > 0:
            last, problem = unknown_ids[0], 'unverified'
        # only a license that was removed or expired after a warning is enforced without another warning
        expected = len(unknown_ids) == 0 and (
            wasExpirationAnnounced(state, tag, now)
            or (tag in state['pending_resets'] and not any(tag in records[x]['tags'] for x in failed))
        )
        # the check does not start at the same second every day
        grace_end = None if expected else getGraceEnd(state, tag, now, tolerance=CHECK_TOLERANCE)
        if grace_end is None:
            finished_tags.append(tag)
            problems.setdefault(problem, {})[tag] = last
            continue
        # there is no saved grace period if the state could not be saved
        last_warning = state['grace'][tag]['notified'] if tag in state['grace'] else None
        due = getDueWarning(grace_end - now - CHECK_TOLERANCE, last_warning, ENFORCEMENT_WARNING_DAYS)
        if due is not None:
            warnings.setdefault((problem, grace_end, due), {})[tag] = last

    # before the warnings, sending them can take a while and a license may be activated in the meantime
    enforced = len(problems) == 0 or enforceLicenses(problems)

    for (problem, grace_end, due), tags in warnings.items():
        if sendLicenseNotice(
            'dSIPRouter: license problem, features will be turned off {}'.format(
                formatDays(grace_end - now - CHECK_TOLERANCE)
            ),
            buildNotice(problem, tags, {x: records.get(x) for x in tags.values() if x is not None}, enforced_at=grace_end)
        ):
            with updateLicenseState() as state:
                for tag in set(tags).intersection(state['grace']):
                    state['grace'][tag]['notified'] = due

    if not enforced:
        return
    if not set(finished_tags).isdisjoint(loadLicenseState()['pending_resets']):
        updatePendingResets(remove=finished_tags)


def loadLicenses():
    """
    Load the licenses from the license server, the ones that could not be confirmed are tried again

    :return:    loaded licenses, name of the error by id for the licenses that failed to load, error if none could be read
    :rtype:     tuple[list[WoocommerceLicense], dict, str|None]
    """

    for delay in (*RETRY_DELAYS, None):
        try:
            licenses, failed = syncLoadableLicensesToGlobalState(claim=True)
            error = None
        except Exception as ex:
            licenses, failed, error = [], {}, type(ex).__name__
        if delay is None or (len(failed) == 0 and error is None):
            return licenses, failed, error
        # all servers run the check at the same time
        time.sleep(delay * random.uniform(0.5, 1.5))


def syncLicenses():
    """
    Refresh the licenses from the license server and check them
    A license that could not be confirmed is not valid until it is, its last known state is used for the warnings

    :return:    whether all licenses were loaded
    :rtype:     bool
    """

    bindLicensesToMachine()
    licenses, failed, error = loadLicenses()

    # not called from the GUI, so logging is not setup yet
    # it is setup after the requests to the license server, they are logged with the license key in the URL
    initSyslogLogger()

    if error is not None:
        IO.logerr('could not load the licenses ({}), using their last known state'.format(error))
        failed = {license_id: error for license_id in loadLicenseState()['licenses']}
    else:
        for license_id, error_name in failed.items():
            IO.logerr('could not load the license {} ({}), using its last known state'.format(license_id, error_name))

    now = recordLicenses(licenses, failed=failed, prune=True, daily=True)
    restoreLicensedFeatures(now)
    checkLicenses([str(lc.id) for lc in licenses], list(failed), now)
    return error is None and len(failed) == 0

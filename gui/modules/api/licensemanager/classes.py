import sys

if sys.path[0] != '/etc/dsiprouter/gui':
    sys.path.insert(0, '/etc/dsiprouter/gui')

import requests, secrets, datetime, email.utils, functools, hashlib, os, random, re, socket, time, uuid
from werkzeug import exceptions as http_exceptions
from util.security import Credentials, AES_CTR
import settings


# ID of the (virtual) hardware, only root can read it so it is written when the service starts
MACHINE_HARDWARE_FILE = os.path.join(os.path.dirname(settings.DSIP_PID_FILE), 'machine_hardware')

# label of an activation on the license server, customers see it in their account
ACTIVATION_LABEL = '{} (dSIPRouter {})'
ACTIVATION_LABEL_REGEX = re.compile(r'([\w.-]+) \(dSIPRouter ([0-9a-f]{32})\)')

class MachineIdentityError(Exception):
    pass

class LicenseInUseError(http_exceptions.Conflict):
    """
    All activations of a license are used by other servers
    """

    def __str__(self):
        return self.description

def getMachineId():
    with open('/etc/machine-id', 'r') as f:
        machine_id = f.read(WoocommerceLicense.MACHINE_ID_LEN)
    if len(machine_id) != WoocommerceLicense.MACHINE_ID_LEN:
        raise MachineIdentityError('the server machine-id is invalid')
    return machine_id

def getMachineBinding():
    """
    Get the ID of the machine a license is stored with

    A copy of a VM often has the same machine ID, but not the same hardware ID

    :return:    ID with the same length as the machine ID
    :rtype:     str
    """

    try:
        with open(MACHINE_HARDWARE_FILE, 'r') as f:
            hardware_id = f.read().strip().lower()
    except OSError:
        hardware_id = ''
    if len(hardware_id) == 0:
        raise MachineIdentityError('the hardware ID is not known, restart dSIPRouter')
    try:
        # the byte order depends on the kernel and the hypervisor
        parsed = uuid.UUID(hardware_id)
        hardware_id = min(parsed.bytes, parsed.bytes_le).hex()
    except ValueError:
        pass
    binding = hashlib.sha256('{}{}'.format(getMachineId(), hardware_id).encode('utf-8'))
    return binding.hexdigest()[:WoocommerceLicense.MACHINE_ID_LEN]

def wcApiPropagateHttpError(method):
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except requests.HTTPError as ex:
            content = ex.response.content.replace(self._license_key.encode('utf-8'), b'<redacted>')
            for activation in getattr(self, '_activations', None) or []:
                content = content.replace(str(activation['token']).encode('utf-8'), b'<redacted>')
            ex.response._content = content
            raise WoocommerceError(response=ex.response)
        except (requests.ConnectionError, requests.Timeout) as ex:
            # the text contains the URL with the license key
            raise type(ex)('the license server could not be reached ({})'.format(type(ex).__name__)) from None

    return wrapper

class WoocommerceError(requests.HTTPError):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
    def __str__(self):
        r_json = self.response.json()
        return '\n'.join(' '.join(r_json['data']['errors'][k]) for k in r_json['data']['errors'])

class WoocommerceLicense(object):
    # this API key is locked down to only allow functionality below
    SERVER = {
        "baseurl": "https://dopensource.com/wp-json/lmfwc/v2/licenses/",
        "key": "ck_068f510a518ff5ecf1cbdcbc7db7f9bac2331613",
        "secret": "cs_5ae2f3decfa59f427a59b41f2e41459d18023dd7",
        "timeout": 5
    }
    # constant salt used for equality checks
    # should not be used for generating a hash that is stored
    CMP_SALT = 'A' * Credentials.SALT_LEN
    # the woocommerce license length may change due to application specific requirements
    # therefore we parse it out based on the length of the machine id, which will not change
    MACHINE_ID_LEN = 32

    def __init__(self, license_key=None, key_combo=None, decrypt=False):
        # set attributes based on clientside data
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
            self._license_key = license_key
            self.__stored = False

            self.bindToMachine()
        elif key_combo is not None:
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
                self._license_key = key_combo[:-WoocommerceLicense.MACHINE_ID_LEN]
                self.__machine_id = key_combo[-WoocommerceLicense.MACHINE_ID_LEN:]
            except IndexError:
                raise ValueError('key_combo is invalid')

            self.__stored = True
            # previous releases only stored the machine ID
            self.__machine_match = self.__machine_id == getMachineId() or self.__machine_id == getMachineBinding()
        else:
            raise ValueError('one of license_key or key_combo is required')

        # set attributes based on serverside data
        # noinspection PyArgumentList
        self.sync()

    def __eq__(self, obj):
        return isinstance(obj, WoocommerceLicense) and \
               secrets.compare_digest(self.hash(WoocommerceLicense.CMP_SALT), obj.hash(WoocommerceLicense.CMP_SALT))

    def __ne__(self, obj):
        return not self.__eq__(obj)

    # allow passing to dict() and iterable()
    def __iter__(self):
        for k, v in self.asDict().items():
            yield k, v

    # only return select attributes in the iterable/dict representation
    def asDict(self):
        return {
            'id': self.id,
            'tags': self.tags,
            'expires': self.expires,
            'active': self.active,
            'valid': self.valid,
            'license_key': self.license_key,
        }

    @property
    def machine_match(self):
        return self.__machine_match

    def bindToMachine(self):
        self.__machine_id = getMachineBinding()
        self.__machine_match = True

    @property
    def tags(self):
        return self._tags

    @property
    def expires(self):
        if self._expires_at is not None:
            return datetime.datetime.strptime(self._expires_at, '%Y-%m-%d %H:%M:%S')
        if self._valid_for is not None:
            return datetime.datetime.strptime(self._created_at, '%Y-%m-%d %H:%M:%S') + datetime.timedelta(days=self._valid_for)
        # no expires set, it is valid forever
        return datetime.datetime.max

    @property
    def activated(self):
        if self._status not in (2, 3):
            return False
        if self._activations is None or not self.__machine_match:
            return self._times_activated > 0
        return self.__findActivation() is not None or self.__hasPreviousActivation()

    @property
    def moved(self):
        """
        Whether the license was activated on this machine but is only active on other machines now
        """
        return self._status in (2, 3) and self.__machine_match and not self.activated and len(self.__getActivations()) > 0

    @property
    def claimable(self):
        """
        Whether this machine can get its own activation without taking the one of another machine

        This is the case if it uses an activation of a previous release or if there is a free one. A free one is also used if all
        activations were released by a server with a previous release, it does that when the license is removed there.
        """
        return self._activations is not None and self.__stored and self.__machine_match and self.__findActivation() is None \
            and self._status in (2, 3) and not self.__isExpired() \
            and (self.__hasPreviousActivation() or self.__hasFreeActivation())

    def __isExpired(self):
        return self.expires <= datetime.datetime.now()

    def __isRefused(self):
        # the status is set to inactive when the license is revoked
        return self._status == 4 or self.__isExpired()

    def __setTimesActivated(self, times_activated):
        # not set before the first activation, the license server uses the higher number as well
        self._times_activated = max(times_activated or 0, len(self.__getActivations()))

    def __hasPreviousActivation(self):
        """
        Whether this machine uses an activation of a previous release, it does not tell which machine it belongs to
        """
        return self.__stored and self.__machine_match and self.__findActivation(deactivated=True) is None \
            and self.__countUnlabelled() > 0

    def __getActivations(self, deactivated=False):
        return [x for x in self._activations or [] if deactivated or x['deactivated_at'] is None]

    def __findActivation(self, machine_id=None, deactivated=False):
        """
        Get the activation of a machine, by default the one the license is stored with
        """
        for activation in self.__getActivations(deactivated):
            match = ACTIVATION_LABEL_REGEX.fullmatch(activation['label'] or '')
            if match is not None and match[2] == (machine_id or self.__machine_id):
                return activation
        return None

    def __getUnlabelled(self):
        return [x for x in self.__getActivations() if ACTIVATION_LABEL_REGEX.fullmatch(x['label'] or '') is None]

    def __countUnlabelled(self):
        # activations made with an old version of the license server are only counted
        return self._times_activated - len(self.__getActivations()) + len(self.__getUnlabelled())

    def __hasFreeActivation(self):
        return not self._times_activated_max or self._times_activated < self._times_activated_max

    @staticmethod
    def __describeActivation(activation):
        match = ACTIVATION_LABEL_REGEX.fullmatch(activation['label'] or '')
        return '#{} {} (activated {})'.format(
            int(activation['id']),
            match[1] if match is not None else 'server at {}'.format(re.sub(r'[^0-9a-fA-F.:]', '', activation['ip_address'] or '') or 'unknown address'),
            re.sub(r'[^0-9: -]', '', activation['created_at'] or '')
        )

    @property
    def active(self):
        return self.activated and self.expires > datetime.datetime.now()

    @property
    def server_time(self):
        """
        Time of the last response from the license server, in local time
        """
        return self._server_time

    def _setServerTime(self, res):
        try:
            self._server_time = email.utils.parsedate_to_datetime(res.headers['Date']).astimezone().replace(tzinfo=None)
        except (KeyError, TypeError, ValueError):
            self._server_time = datetime.datetime.now()

    @property
    def license_key(self):
        return self._license_key

    @property
    def valid(self):
        return self.active and self.machine_match

    @property
    def id(self):
        return self._id

    @wcApiPropagateHttpError
    def sync(self):
        res = requests.get(
            WoocommerceLicense.SERVER['baseurl'] + self._license_key,
            auth=(
                WoocommerceLicense.SERVER['key'],
                WoocommerceLicense.SERVER['secret']
            ),
            timeout=WoocommerceLicense.SERVER['timeout']
        )
        res.raise_for_status()
        r_json = res.json()

        if 'errors' in r_json['data']:
            raise requests.HTTPError(response=res)

        self._id = r_json['data']["id"]
        # self._order_id = r_json['data']["orderId"]
        # self._user_id = r_json['data']["userId"]
        self._expires_at = r_json['data']["expiresAt"]
        self._valid_for = r_json['data']["validFor"] if r_json['data']["validFor"] != 0 else None
        # self._source = r_json['data']["source"]
        self._status = r_json['data']["status"]
        self._times_activated_max = r_json['data']["timesActivatedMax"]
        self._created_at = r_json['data']["createdAt"]
        # self._created_by = r_json['data']["createdBy"]
        self._updated_at = r_json['data']["updatedAt"]
        # self._updated_by = r_json['data']["updatedBy"]
        self._tags = r_json['data']['tags']
        # live and deactivated ones, None if the license server does not return them
        self._activations = r_json['data'].get('activationData')
        self.__setTimesActivated(r_json['data']['timesActivated'])
        self._setServerTime(res)

    @wcApiPropagateHttpError
    def activate(self):
        """
        Add an activation for this machine
        """
        res = requests.get(
            WoocommerceLicense.SERVER['baseurl'] + 'activate/' + self._license_key,
            params={'label': ACTIVATION_LABEL.format(
                re.sub(r'[^\w.-]', '', socket.gethostname(), flags=re.ASCII) or 'unknown', getMachineBinding()
            )},
            auth=(
                WoocommerceLicense.SERVER['key'],
                WoocommerceLicense.SERVER['secret']
            ),
            timeout=WoocommerceLicense.SERVER['timeout']
        )
        res.raise_for_status()
        r_json = res.json()

        if 'errors' in r_json['data']:
            raise requests.HTTPError(response=res)

        self._times_activated_max = r_json['data']['timesActivatedMax']
        self._updated_at = r_json['data']['updatedAt']
        if self._activations is not None:
            self._activations = [*self._activations, r_json['data']['activationData']]
        self.__setTimesActivated(r_json['data']['timesActivated'])
        self._setServerTime(res)

        return r_json.get('success', False)

    def __ensureActivated(self):
        try:
            self.activate()
        except requests.RequestException:
            time.sleep(2)
            self.sync()
            # it may have been activated although there was no answer
            if self.__findActivation(getMachineBinding()) is None:
                self.activate()

    def activateHere(self, move=False, activation_id=None):
        """
        Activate a license on this machine

        :param move:            whether to release the activation of another machine if there is no free one
        :type move:             bool
        :param activation_id:   the activation to release, required if it is not clear which one
        :type activation_id:    int|None
        :return:                whether an activation was added, False if it was already activated on this machine
        :rtype:                 bool
        """

        # nothing is released if it is not known
        binding = getMachineBinding()
        self.sync()
        # the activation of the other machine is kept if the license server is going to refuse this one
        if activation_id is not None and not self.__isRefused():
            self.__releaseOther(move, activation_id)
        added = self.__findActivation(binding) is None
        if added:
            if self.claimable:
                self.claim()
            else:
                if not self.__hasFreeActivation() and not self.__isRefused():
                    self.__releaseOther(move)
                self.__ensureActivated()
        self.bindToMachine()
        return added

    def claim(self):
        """
        Get an activation that belongs to this machine, the one of a previous release is replaced
        """

        self.__releasePrevious()
        self.__ensureActivated()

    def __releasePrevious(self):
        """
        Release the activation of a previous release

        :return:    whether it was released
        :rtype:     bool
        """

        if not self.__hasPreviousActivation():
            return False
        unlabelled = self.__getUnlabelled()
        activations = self.__getActivations()
        if len(unlabelled) == len(activations) and self._times_activated > len(activations):
            # some are only counted and can not be released one by one, the other servers get a free one with their next check
            self.deactivate()
            if self._times_activated > 0:
                self.deactivate()
            return True
        if len(unlabelled) > 0:
            # other servers may do the same at this moment
            self.deactivate(random.choice(unlabelled)['token'])
            return True
        return False

    def __releaseOther(self, move, activation_id=None):
        """
        Release the activation of another machine
        """

        activations = self.__getActivations()
        # the machine this one was copied from
        previous = self.__findActivation()
        if activation_id is not None:
            selected = [x for x in activations if int(x['id']) == activation_id]
        else:
            selected = activations if previous is None else [previous]

        unknown = self._times_activated - len(activations)
        servers = ', '.join([
            *(self.__describeActivation(x) for x in activations), *(['{} unknown server(s)'.format(unknown)] if unknown > 0 else [])
        ])
        if not move:
            raise LicenseInUseError(
                'The license is already used on another server: {}. If that server is not used anymore, activate the license '
                'again and select "Move from another server" (-move on the command line).'.format(servers)
            )
        if activation_id is not None and any(int(x['id']) == activation_id for x in self.__getActivations(deactivated=True)) \
                and len(selected) == 0:
            # it was released before
            return
        if activation_id is not None and len(selected) == 0:
            raise LicenseInUseError('The license has no activation #{}, it is used on: {}'.format(activation_id, servers))
        if len(selected) > 1 or (activation_id is None and previous is None and unknown > 0 and len(activations) > 0):
            raise LicenseInUseError(
                'The license is used on more than one server, select the number of the one that is not used anymore: {}{}'.format(
                    servers, '. Contact support if it is an unknown one.' if unknown > 0 else ''
                )
            )
        self.deactivate(selected[0]['token'] if len(selected) > 0 else None)

    def release(self):
        """
        Release the activation of this machine when a license is removed, the ones of other machines are not touched

        :return:    whether an activation was released on the license server
        :rtype:     bool
        """

        if not self.__machine_match:
            return False
        self.sync()
        if self._activations is None:
            self.deactivate()
            return True
        activation = self.__findActivation()
        if activation is None:
            return self.__releasePrevious()
        self.deactivate(activation['token'])
        return True

    @wcApiPropagateHttpError
    def deactivate(self, token=None):
        """
        Release an activation

        :param token:   token of the activation, None releases the activations of all machines
        :type token:    str|None
        """
        res = requests.get(
            WoocommerceLicense.SERVER['baseurl'] + 'deactivate/' + self._license_key,
            params=None if token is None else {'token': token},
            auth=(
                WoocommerceLicense.SERVER['key'],
                WoocommerceLicense.SERVER['secret']
            ),
            timeout=WoocommerceLicense.SERVER['timeout']
        )
        res.raise_for_status()
        r_json = res.json()

        if 'errors' in r_json['data']:
            raise requests.HTTPError(response=res)

        self._times_activated_max = r_json['data']['timesActivatedMax']
        self._updated_at = r_json['data']['updatedAt']
        if self._activations is not None:
            changed = r_json['data']['activationData']
            changed = {x['id']: x for x in (changed if isinstance(changed, list) else [changed])}
            self._activations = [changed.get(x['id'], x) for x in self._activations]
        self.__setTimesActivated(r_json['data']['timesActivated'])

        return r_json.get('success', False)

    def hash(self, salt=None):
        return Credentials.hashCreds('{}{}'.format(self._license_key, self.__machine_id), salt)

    # need original key for queries to woocommerce
    # format: <license_key><machine_id>
    def encrypt(self):
        return AES_CTR.encrypt('{}{}'.format(self._license_key, self.__machine_id))
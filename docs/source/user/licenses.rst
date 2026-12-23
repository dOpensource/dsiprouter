.. _licenses:

Licenses
^^^^^^^^

Licenses are added and removed under System Settings -> License Manager or with ``dsiprouter licensemanager``.
A license belongs to a single machine. In a cluster each node needs its own license and its own settings.

.. contents::
   :local:
   :depth: 1

How Licenses Are Checked
------------------------

Every night at 00:00 the node asks the license server whether its licenses are still valid.
A license that is confirmed is valid until the next daily check.

If a license can not be confirmed, nothing is turned off right away.
The check tries again a few times within some minutes. If it still fails, a countdown of 7 days starts:

======================================  ==================================================================
When                                    What happens
======================================  ==================================================================
The daily check fails the first time    Warning: the features will be turned off in 7 days
2 days before                           Warning: the features will be turned off in 2 days
1 day before                            Warning: the features will be turned off in 1 day
7 days after the first failed check     **Enforcement:** the features are turned off and a notice is sent
======================================  ==================================================================

- Everything keeps working during the countdown.
- The countdown ends as soon as the license is confirmed again. If a warning was sent, a message says that it no longer applies.
- Each message explains what is wrong, which of your services are affected and how to fix it.
- The warnings are also shown at the top of each page in the UI until the problem is fixed.

These problems start the countdown:

- the license server can not be reached or does not give a usable answer
- the license was moved to another machine or this server is a copy, see `Moving or Copying a Server`_
- the license is no longer active on the license server
- the license expired and no expiration warning was sent before

Licenses That Expire
--------------------

A warning is sent 30, 14, 7, 2 and 1 day(s) before a license expires.
These warnings replace the countdown: if the license is not renewed, the features are turned off by the first daily check after
the expiration date.

After a renewal click Refresh in the License Manager. The next daily check picks it up as well.
Licenses without an expiration date do not get these warnings.

.. _license_enforcement:

What Enforcement Means
----------------------

Only the features of the license in question are turned off. All other calls and features continue to work.

=================  =======================  =============================================================================
License Tag        Feature                  What stops working
=================  =======================  =============================================================================
DSIP_CORE          Core Subscription        - Software that uses the dSIPRouter API, API tokens are no longer accepted
                                            - Email alerts about call limits and failing endpoints
                                            - The pages for call detail records (CDRs) and upgrades
                                            - Creating more than 2 voice agents

                                            Phone calls are not affected.
DSIP_MSTEAMS       Microsoft Teams          Microsoft Teams users can not make or receive calls through this server.
                                            New calls from and to Teams are rejected with the SIP response
                                            ``403 MSTeams Not Licensed``. Calls that are already connected are not cut off.
                                            Teams domains can not be added, changed or tested in the UI.
DSIP_STIRSHAKEN    STIR/SHAKEN              Outgoing calls are sent without a STIR/SHAKEN signature. They may be shown as
                                            spam, and some carriers block them. The caller ID of incoming calls is not
                                            checked.
DSIP_TRANSNEXUS    TransNexus               Calls are sent without TransNexus. Outgoing calls are not signed or checked for
                                            fraud, they may be shown as spam or blocked by some carriers. Incoming calls
                                            are not verified.
=================  =======================  =============================================================================

The configuration of the features (domains, hosts, prefixes, certificates) is always kept.

After the license is confirmed again:

- The Core Subscription and Microsoft Teams work again without any other steps.
- STIR/SHAKEN and TransNexus have to be turned on again on their page under System Settings, then reload Kamailio.
  Enforcement turns off these settings:

===================     ========================================================================
License Tag             Settings
===================     ========================================================================
DSIP_TRANSNEXUS         ``TRANSNEXUS_AUTHSERVICE_ENABLED``, ``TRANSNEXUS_VERIFYSERVICE_ENABLED``
DSIP_STIRSHAKEN         ``STIR_SHAKEN_ENABLED``
===================     ========================================================================

After a restart of Kamailio it can take up to a minute until calls from and to Microsoft Teams are rejected again.

There is no countdown when:

- a license is removed in the License Manager or with ``dsiprouter licensemanager``, its features are turned off right away
- a feature is used on a machine that never had a valid license for it, the next daily check or Kamailio reload turns it off.
  This includes the nodes of a cluster that share the Microsoft Teams domains but do not have their own license
- the daily checks did not run for more than 7 days, for example because the server was turned off, and the first check fails
- the clock of the server is more than a day behind the last check and the license server can not be reached

How to Fix a License Problem
----------------------------

=============================================  ===========================================================================
Message                                        What to do
=============================================  ===========================================================================
The server got no usable answer from the       Make sure the node can reach ``https://dopensource.com`` (outgoing TCP port
license server                                 443). Check the firewall, proxy and DNS. To test it, run
                                               ``curl -I https://dopensource.com`` on the node. Then click Refresh in the
                                               License Manager.
The license was activated on another machine   See `Moving or Copying a Server`_.
The license expired                            Renew it at the `dSIPRouter Marketplace
                                               <https://dopensource.com/product-category/dsiprouter/>`_, then click Refresh.
                                               If you got a new license key, add it in the License Manager.
The license is no longer active                Add the license key again in the License Manager. If that fails, check the
                                               status of your subscription.
There is no license                            Buy a license and add the key in the License Manager.
The hardware ID could not be determined        Run ``dsiprouter restart -dsiprouter``, then click Refresh.
The clock of the server is wrong               Run ``timedatectl set-ntp true``, then click Refresh.
=============================================  ===========================================================================

To see the status of a license on the command line run ``dsiprouter licensemanager -check tag=<license tag>``.
During a countdown it also shows the date of the enforcement.

.. _license_move:

Moving or Copying a Server
--------------------------

A license is activated for one machine. The machine is recognized by the machine ID of the operating system and the hardware ID of
the server or VM. Both are checked, because a copied VM often has the same machine ID as the original.

**A new server replaces the old one**

This works for a new installation, a cloned VM, a backup that was restored on a new VM, and for new hardware.
It does not matter whether the old server still exists or the license was deactivated before.

1) On the new server open System Settings -> License Manager and click Add.

2) Enter the same license key and select "Move from another server".

On the command line run ``dsiprouter licensemanager -activate -move <license key>``, or
``dsiprouter licensemanager -import -move <file>`` for multiple licenses.

If the license is used on more than one server, a message lists the servers with a number.
Repeat the steps with the number of the server that is not used anymore (``-move=<number>`` on the command line).

If the license can be used on more servers than it is activated on, it stays active on the old server as well, unless you enter its number.

If the old server is still running, remove the license there, this does not affect the new server.
Otherwise the old server notices with its next daily check that the license was moved and the countdown of 7 days starts there.
A server that still has the license takes a free activation again if there is one.

.. warning::

   This is different if the old server runs a version before 0.795: it does not notice that the license was moved, and removing the
   license there deactivates it on all servers. Shut the old server down, or upgrade all servers that
   use the license and wait for their next daily check before you move it.
   A server with version 0.795 or later that was deactivated this way activates the license again with its next daily check.

On a cloned or restored VM the features do not have to be turned off or configured again.
Until the license is moved the countdown of 7 days applies there.

**Both servers stay in use**

Each server needs its own license.

1) On the new server add the new license key in the License Manager.

2) Remove the copied license on the new server. This does not affect the original server.

**A server is removed**

``dsiprouter uninstall`` deactivates the licenses of the server, they can be used on another server right away.
To do this without uninstalling run ``dsiprouter licensemanager -clear``.
If a server was deleted without either of them, move the license as described above.

.. note::

   Licenses that were activated before version 0.795 are not assigned to a machine yet. This is done by the first daily check after the
   upgrade. If a server was copied before the upgrade, only one of them gets the license. The other one gets a warning.

Moving a VM to another host without changing its hardware ID (live migration) does not affect the license.
Some hypervisors ask whether a VM was moved or copied, choose "moved" only if the original is not used anymore.

Receive the Messages by Email
-----------------------------

1) Click on System Settings -> Global Settings.

2) Set ``DSIP_LICENSE_EMAIL`` to the address, separate multiple addresses with a comma, and click Save.

3) Make sure the email server is configured, see the ``MAIL_`` settings on the same page.

When ``DSIP_LICENSE_EMAIL`` is empty the messages are only written to the system log and shown in the UI.
An email that could not be sent is sent again with the next daily check.

Technical Details
-----------------

- An activation is stored on the license server with the hostname and an ID calculated from the machine ID and the hardware ID.
  You see them in the list of activations of the license in your account on ``https://dopensource.com``.
- The daily check is started by cron and also works when the UI is not running.
- Enforcement is applied to the running Kamailio. If that fails the UI shows that a reload is required.
- When Kamailio is reloaded, a feature that is turned on in ``settings.py`` without a valid license or countdown is sent as turned off.
- The last known state of the licenses is stored in ``/etc/dsiprouter/gui/license_state.json``. Do not change or remove the file,
  without it there is no countdown until a license was confirmed again.
- After the upgrade to version 0.795 the hardware ID is stored with the existing licenses. On a server with existing licenses the
  countdown applies once to all features that are used without a valid license at that time.
- The hardware ID is written to ``/run/dsiprouter/machine_hardware`` each time dSIPRouter or Kamailio starts.
  In a container the MAC address of the default network interface is used, give the container a fixed MAC address.

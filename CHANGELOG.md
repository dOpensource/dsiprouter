[//]: # (START_SECTION HEADER)
## CHANGELOG

Changes that are not released yet and the changes in the last release. For older releases see the [release notes](https://github.com/dOpensource/dsiprouter/releases).



[//]: # (END_SECTION HEADER)
[//]: # (START_SECTION COMMITS
4fedae9ba66965781ff711a818d367d07d9f93f0
e2fe0d2d4f45ecc0047eb80c462ed83d5a19110a
b87b932efeb4cf63e43a4104a9161829d83cf1c9
71c371faccbb5cdf053e4c7e9daccc9f11d11236
131475eb6ce71623f366bd60cdb4dd68c2a77222
7919a29985e7b4c3a0a2d342f3fb7a6935b1d25f
ad1013550a40a015a6758446e5aa53b32c0d1baf
1d63fb526a3efbd855b97e5c19dc2662b9733753
f0afb8dda3788b5166b4c3df4d052656baa9e4b9
1f6e3d520c1dec26faa27507b45dc89d1dc2aba7
b127d607db3621a183b3d5ed94cfcb48690c2877
db247dccf13ddcef091e6ef18c48591cde2398aa
8d427c1246311af73e31a21174c681fadd8f4e25
1b4e999fc2be0dafe11d46895cb6c6229734b40c
7da0285b7ccc09f1a1b52e6a186ec1c0947d4c38
fe4eaf26b20a188f4c8309bdbd9cc5c4a0a373fd
1313305d0fa9699fcf281a07b0d9ab256f3ddefd
293fdf1ebffb19651815a2a73f2ff3c4f6323d89
ca11483e291a57feacdf412f8aab344652ce4709
c4b5a724179c9364fd56df7951960f3b6a3e853f
6a4daba618fa4d57cfc22e437fe566c2fa13b5d1
f646168b15bbbcecaf0f939d1beb466ae14b4aaa
214f6c24997d9616719259c315add72e168799e6
9ea1482be9a071afec40612b4157706e44c8acbb
48e9e83d6cbb116f8480d42f83ec97d8cad1211b
6c0c0db44d71db4a35493542040bb6dbc4d6c0ae
0e63cd55cb9c15f69f952941e04d10c591b9bd56
506433b55f4ba3b418a67810116191d7c1bfede6
73f85e476c8d9e548a51184e735396d878c0c612
067ad00e53934ce03e0a80942fec991792d37543
bb337d4a61c103046f7b6639ae8a3be429828a35
ae6620daa6df111b62f9f7252aba098a31d728c1
67f11396bef2c96a6b66242eeeabae1a74e80a56
331c3773024861e34b8caf0f248ec6e9cb7f2dfb
42d0b4be8857fc07910474a94d30d19490ce79fd
cf1765637f4d7d5469f4c79c0eb669228d3077fd
f215951dc9d63736f340a28da7fda788bd3eee4b
END_SECTION COMMITS)
[//]: # (START_SECTION RELEASE v0.794-rel)
## v0.794-rel

> Released: 2026-11-26  


[//]: # (END_SECTION RELEASE v0.794-rel)
[//]: # (START_SECTION 4fedae9ba66965781ff711a818d367d07d9f93f0)
### fix(kamailio): listen on secondary public ip

> Commit: [4fedae9ba66965781ff711a818d367d07d9f93f0](https://github.com/dOpensource/dsiprouter/commit/4fedae9ba66965781ff711a818d367d07d9f93f0)  
> Date: Wed, 25 Nov 2026 18:42:21 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- With a reserved IP on a DigitalOcean droplet only one of the two public
- addresses answered SIP, and the Record-Route always named the reserved
- IP even when the call was sent to the droplet IP.
- - detect a public address assigned next to the NAT'd internal address
- as SECONDARY_IP_ADDR, dynamic network mode with serverside NAT only
- - listen on it directly, behind the new WITH_SECONDARY_ADDR define
- - record route with the address of the socket the request arrived on,
- and a double Record-Route when the sending socket is on the other one
- - keep requests received on the secondary address on that address when
- the outgoing transport differs
- Deployments without a secondary address are unchanged.


---

[//]: # (END_SECTION 4fedae9ba66965781ff711a818d367d07d9f93f0)
[//]: # (START_SECTION e2fe0d2d4f45ecc0047eb80c462ed83d5a19110a)
### fix(network): use route source as internal ip

> Commit: [e2fe0d2d4f45ecc0047eb80c462ed83d5a19110a](https://github.com/dOpensource/dsiprouter/commit/e2fe0d2d4f45ecc0047eb80c462ed83d5a19110a)  
> Date: Wed, 25 Nov 2026 18:40:59 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- The internal IP was taken from the first address on the default route
- interface. A DigitalOcean droplet carries its public IP and the anchor
- IP on the same interface, so once dsip-net-cfg points the default route
- at the anchor gateway for a reserved IP the public IP was still chosen.
- Kamailio and rtpengine then bound the public IP while advertising the
- reserved IP, and nothing answered on the reserved IP.
- - resolve the internal IP as the source address the kernel selects for
- routes out of the default interface, falling back to the first address
- - derive the internal subnet from that same address


---

[//]: # (END_SECTION e2fe0d2d4f45ecc0047eb80c462ed83d5a19110a)
[//]: # (START_SECTION b87b932efeb4cf63e43a4104a9161829d83cf1c9)
### docs(changelog): add the latest commits

> Commit: [b87b932efeb4cf63e43a4104a9161829d83cf1c9](https://github.com/dOpensource/dsiprouter/commit/b87b932efeb4cf63e43a4104a9161829d83cf1c9)  
> Date: Wed, 25 Nov 2026 13:02:16 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  




---

[//]: # (END_SECTION b87b932efeb4cf63e43a4104a9161829d83cf1c9)
[//]: # (START_SECTION 71c371faccbb5cdf053e4c7e9daccc9f11d11236)
### docs(gui): document users, CDRs, backups, limits

> Commit: [71c371faccbb5cdf053e4c7e9daccc9f11d11236](https://github.com/dOpensource/dsiprouter/commit/71c371faccbb5cdf053e4c7e9daccc9f11d11236)  
> Date: Wed, 25 Nov 2026 13:02:15 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- Adds the pages that were missing from the GUI documentation:
- - users and roles: what each role can access and how users are managed
- - call detail records: the CDR page and the link to the call in Homer
- - backup and restore of the kamailio DB from the UI
- - rate limiting: the pike settings and the banned hosts


---

[//]: # (END_SECTION 71c371faccbb5cdf053e4c7e9daccc9f11d11236)
[//]: # (START_SECTION 131475eb6ce71623f366bd60cdb4dd68c2a77222)
### chore(release): set release number to 0.794

> Commit: [131475eb6ce71623f366bd60cdb4dd68c2a77222](https://github.com/dOpensource/dsiprouter/commit/131475eb6ce71623f366bd60cdb4dd68c2a77222)  
> Date: Wed, 25 Nov 2026 13:02:15 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- The v0.794 migration only runs from project files that carry this
- version, the next upgrade reads the installed version from them.


---

[//]: # (END_SECTION 131475eb6ce71623f366bd60cdb4dd68c2a77222)
[//]: # (START_SECTION 7919a29985e7b4c3a0a2d342f3fb7a6935b1d25f)
### docs(changelog): update and group by release

> Commit: [7919a29985e7b4c3a0a2d342f3fb7a6935b1d25f](https://github.com/dOpensource/dsiprouter/commit/7919a29985e7b4c3a0a2d342f3fb7a6935b1d25f)  
> Date: Wed, 25 Nov 2026 12:57:47 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- Adds the commits since the last update and groups all commits under
- the release they were first part of. The existing entries are
- unchanged.


---

[//]: # (END_SECTION 7919a29985e7b4c3a0a2d342f3fb7a6935b1d25f)
[//]: # (START_SECTION ad1013550a40a015a6758446e5aa53b32c0d1baf)
### fix(changelog): rework changelog update logic

> Commit: [ad1013550a40a015a6758446e5aa53b32c0d1baf](https://github.com/dOpensource/dsiprouter/commit/ad1013550a40a015a6758446e5aa53b32c0d1baf)  
> Date: Wed, 25 Nov 2026 12:57:46 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- Updating an existing changelog did not finish in a usable time and
- could lose entries:
- - the commits to add and to remove were found by comparing every
- commit of the branch with every commit of the changelog in bash
- - the new changelog was written to the file the old sections were
- still being read from, which truncates it first
- The changelog is now assembled in one pass. The section of a commit
- that the changelog already has is reused as it is, sections are only
- created for new commits and the result is written through a temporary
- file. Updating takes less than a second, creating the changelog from
- scratch a few seconds. GNU parallel is no longer needed.
- Commits are grouped under a heading for the release they were first
- part of, found from the tags matching RELEASE_TAG_PATTERN, commits
- that are not released yet are listed first. Sections are written in
- git log order.
- The remote is no longer requested on every commit to find out whether
- it is GitLab when it is github.com or gitlab.com, and HEAD is not
- amended when the changelog could not be created.


---

[//]: # (END_SECTION ad1013550a40a015a6758446e5aa53b32c0d1baf)
[//]: # (START_SECTION 1d63fb526a3efbd855b97e5c19dc2662b9733753)
### docs(install): list Debian 13 as supported

> Commit: [1d63fb526a3efbd855b97e5c19dc2662b9733753](https://github.com/dOpensource/dsiprouter/commit/1d63fb526a3efbd855b97e5c19dc2662b9733753)  
> Date: Wed, 25 Nov 2026 12:44:26 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- Debian 13 (trixie) is supported since 0.79, the OS support table of
- the install docs did not list it.


---

[//]: # (END_SECTION 1d63fb526a3efbd855b97e5c19dc2662b9733753)
[//]: # (START_SECTION f0afb8dda3788b5166b4c3df4d052656baa9e4b9)
### docs(api): add inbound, CDR and user API examples

> Commit: [f0afb8dda3788b5166b4c3df4d052656baa9e4b9](https://github.com/dOpensource/dsiprouter/commit/f0afb8dda3788b5166b4c3df4d052656baa9e4b9)  
> Date: Wed, 25 Nov 2026 12:44:26 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- Documents what changed in the API since 0.793:
- - hard forwarding in the inbound mapping API
- - the dt_from and dt_to filters of the CDR API, dtfilter is still
- accepted in place of dt_from
- - the /api/v1/auth/user endpoints require the API token, from a
- session of the UI they require the dsip_admin role


---

[//]: # (END_SECTION f0afb8dda3788b5166b4c3df4d052656baa9e4b9)
[//]: # (START_SECTION 1f6e3d520c1dec26faa27507b45dc89d1dc2aba7)
### feat(upgrade): add v0.794 migration and schema

> Commit: [1f6e3d520c1dec26faa27507b45dc89d1dc2aba7](https://github.com/dOpensource/dsiprouter/commit/1f6e3d520c1dec26faa27507b45dc89d1dc2aba7)  
> Date: Wed, 25 Nov 2026 12:44:25 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- Supports upgrading from 0.78, 0.79, 0.791, 0.792 and 0.793. The script
- is based on the v0.793 migration, what it does for each installed
- version follows the diff between that release tag and this release.
- - 0.793: nothing under kamailio/ and no table of its DB changed, so
- kamailio is not reinstalled and its DB is not dropped and replayed.
- Its config is updated, schema.sql is applied and the version is set
- in dsip_settings. dSIPRouter is reinstalled.
- - 0.79, 0.791, 0.792: kamailio is reinstalled as well (pike patch, new
- configs), its DB is dumped before and replayed after the reinstall.
- - 0.78: rtpengine is always reinstalled, its user could not read the
- config of that layout once the config dir belongs to the dsiprouter
- group. Unchanged nginx and dnsmasq unit files get the drop-in later
- releases install. The install has to be located in /opt/dsiprouter.
- The license store of dsip_settings is kept as the reinstalled GUI
- wrote it when settings are loaded from the DB.
- For every version the script
- - moves itself to its own systemd scope when it was started by the GUI
- service, which it stops
- - refuses new project files in a directory other users can change
- - removes the project files this release no longer has
- - replaces the installed copies of the dnsmasq pre-start scripts
- - replaces the CLI when the installer is not run
- - copies its output to the log the GUI shows
- - only restores the kamailio DB after a step wrote to it, a kamailio
- that was not reinstalled is stopped for the restore
- The script refuses to run when gui/settings.py of the new project
- files is not version 0.794.


---

[//]: # (END_SECTION 1f6e3d520c1dec26faa27507b45dc89d1dc2aba7)
[//]: # (START_SECTION b127d607db3621a183b3d5ed94cfcb48690c2877)
### Link CDR Call IDs to Homer

> Commit: [b127d607db3621a183b3d5ed94cfcb48690c2877](https://github.com/dOpensource/dsiprouter/commit/b127d607db3621a183b3d5ed94cfcb48690c2877)  
> Date: Wed, 25 Nov 2026 00:25:00 +0000  
> Author: Mack Hendricks (mack@dopensource.com)  
> Committer: Mack Hendricks (mack@dopensource.com)  
> Signed:   


- - Call ID values on the Call Detail Records screen link to
- https://HOMER_HEP_HOST/?call_id=<id>&from=<ms>&to=<ms> (opens in a new tab)
- - from = call start - 60 seconds
- - to = call start + duration, or + 5 minutes when duration is 0
- - HOMER_HEP_HOST comes from settings.py; no link when it is empty
- Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>


---

[//]: # (END_SECTION b127d607db3621a183b3d5ed94cfcb48690c2877)
[//]: # (START_SECTION db247dccf13ddcef091e6ef18c48591cde2398aa)
### Upgrade to any supported release and track beta releases

> Commit: [db247dccf13ddcef091e6ef18c48591cde2398aa](https://github.com/dOpensource/dsiprouter/commit/db247dccf13ddcef091e6ef18c48591cde2398aa)  
> Date: Mon, 23 Nov 2026 13:13:37 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- The GUI could only upgrade to the latest release and the CLI needed the
- release to be named. A release can be upgraded to when its upgrade
- settings (resources/upgrade/<release>/settings.json at its tag) list the
- installed version under depends.
- - releases.py finds those releases in the tracked repo, it is used by
- the GUI and run by the CLI
- - GUI: the upgrade page lists the supported releases, the chosen one is
- requested and checked again by the request handler
- - GUI: the releases are looked up in the background, the page loads
- itself again until they are known or the lookup failed, a failed
- lookup is shown with its reason
- - CLI: dsiprouter upgrade -list, -rel accepts a version or a release
- tag, without -rel the latest supported release is installed
- - GIT_TRACK_BETA_RELEASES in the upgrade settings (default False) adds
- releases published as a pre-release on GitHub and tags such as
- v0.794-beta
- - GIT_RELEASE_URL is only needed for repos that are not on github.com


---

[//]: # (END_SECTION db247dccf13ddcef091e6ef18c48591cde2398aa)
[//]: # (START_SECTION 8d427c1246311af73e31a21174c681fadd8f4e25)
### Show upgrade settings that can not be read on the upgrade page

> Commit: [8d427c1246311af73e31a21174c681fadd8f4e25](https://github.com/dOpensource/dsiprouter/commit/8d427c1246311af73e31a21174c681fadd8f4e25)  
> Date: Tue, 24 Nov 2026 09:33:07 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- The upgrade page answered with the generic server error when the
- upgrade settings could not be read or did not set GIT_RELEASE_URL.
- The page is now shown with that as the reason the latest release could
- not be looked up, starting an upgrade is refused with the same reason.


---

[//]: # (END_SECTION 8d427c1246311af73e31a21174c681fadd8f4e25)
[//]: # (START_SECTION 1b4e999fc2be0dafe11d46895cb6c6229734b40c)
### Record an upgrade request that is turned down as a failed upgrade

> Commit: [1b4e999fc2be0dafe11d46895cb6c6229734b40c](https://github.com/dOpensource/dsiprouter/commit/1b4e999fc2be0dafe11d46895cb6c6229734b40c)  
> Date: Tue, 24 Nov 2026 09:17:32 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- The handler of the upgrade requests removed the result of the last
- upgrade before it checked the release in the request. A request with an
- invalid release left no result and the log of the last upgrade behind:
- the GUI could not tell that the upgrade it asked for was turned down.
- The log is now replaced first. When the release is invalid the reason
- is written to the new log and the result is exit code 1. What was
- requested is not written to the log. The request is held back like a
- valid one, the log can not be replaced more often than an upgrade can
- be requested.


---

[//]: # (END_SECTION 1b4e999fc2be0dafe11d46895cb6c6229734b40c)
[//]: # (START_SECTION 7da0285b7ccc09f1a1b52e6a186ec1c0947d4c38)
### Accept upgrade settings that list a single version to upgrade from

> Commit: [7da0285b7ccc09f1a1b52e6a186ec1c0947d4c38](https://github.com/dOpensource/dsiprouter/commit/7da0285b7ccc09f1a1b52e6a186ec1c0947d4c38)  
> Date: Mon, 23 Nov 2026 13:13:36 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- The upgrade settings of the oldest releases give "depends" as a string
- instead of a list, which failed the version check of the upgrade.


---

[//]: # (END_SECTION 7da0285b7ccc09f1a1b52e6a186ec1c0947d4c38)
[//]: # (START_SECTION fe4eaf26b20a188f4c8309bdbd9cc5c4a0a373fd)
### Replace the existing certificate when one is uploaded again

> Commit: [fe4eaf26b20a188f4c8309bdbd9cc5c4a0a373fd](https://github.com/dOpensource/dsiprouter/commit/fe4eaf26b20a188f4c8309bdbd9cc5c4a0a373fd)  
> Date: Mon, 23 Nov 2026 13:13:36 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- Uploading a certificate for a domain that already had one added a
- second row for the domain, and a second TLS profile to the kamailio
- config. The row is now updated and the profile is only added when the
- domain has none. replace_default_cert is sent as a string, "false" was
- treated as true.


---

[//]: # (END_SECTION fe4eaf26b20a188f4c8309bdbd9cc5c4a0a373fd)
[//]: # (START_SECTION 1313305d0fa9699fcf281a07b0d9ab256f3ddefd)
### Restore the packages when an upgrade fails

> Commit: [1313305d0fa9699fcf281a07b0d9ab256f3ddefd](https://github.com/dOpensource/dsiprouter/commit/1313305d0fa9699fcf281a07b0d9ab256f3ddefd)  
> Date: Mon, 23 Nov 2026 13:13:36 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- The v0.793 migration reinstalls kamailio and rtpengine, which upgrades
- their packages. When the upgrade failed the configs were restored but
- the new packages stayed installed.
- An installable copy of every kamailio and rtpengine package is saved
- before the upgrade (repacked from the installed files, or downloaded)
- together with the package sources and the kamailio modules directory.
- When the upgrade fails packages it added are removed and the saved ones
- are reinstalled.


---

[//]: # (END_SECTION 1313305d0fa9699fcf281a07b0d9ab256f3ddefd)
[//]: # (START_SECTION 293fdf1ebffb19651815a2a73f2ff3c4f6323d89)
### Look up the latest release without blocking the GUI

> Commit: [293fdf1ebffb19651815a2a73f2ff3c4f6323d89](https://github.com/dOpensource/dsiprouter/commit/293fdf1ebffb19651815a2a73f2ff3c4f6323d89)  
> Date: Tue, 24 Nov 2026 07:01:27 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- The GUI handles one request at a time. The upgrade page asked the
- releases API while its request was handled, without a timeout: a slow
- or unreachable API kept every other request waiting, for every user.
- The lookup now runs in a thread (util.pyasync.BackgroundResult), with a
- connect and a read timeout. The page is returned right away, says that
- the release is being looked up and loads itself again until the result
- is there. The result is used for five minutes and refreshed in the
- background. An upgrade can not be started before the release is known.
- A lookup that fails is shown on the page with its reason, the page does
- not load itself again and the lookup is tried again when the page is
- opened 30 seconds later. This includes a lookup that has not finished
- after 60 seconds and a response of the API that is not a success. When
- a refresh fails the release found before is kept, it is shown with the
- error and can still be upgraded to.
- A thread can not be stopped: a lookup that has not finished in time is
- given up on and tried again like a failed one, while no more than three
- of them are still running. A result it returns later is used.


---

[//]: # (END_SECTION 293fdf1ebffb19651815a2a73f2ff3c4f6323d89)
[//]: # (START_SECTION ca11483e291a57feacdf412f8aab344652ce4709)
### Limit how often the dsiprouter user can have the services restarted

> Commit: [ca11483e291a57feacdf412f8aab344652ce4709](https://github.com/dOpensource/dsiprouter/commit/ca11483e291a57feacdf412f8aab344652ce4709)  
> Date: Tue, 24 Nov 2026 07:01:27 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- The dsiprouter user files restart and upgrade requests through the
- request queues, root restarts the services for each of them. Nothing
- limited the rate: requests filed in a loop kept kamailio, rtpengine and
- the GUI restarting.
- A restart or upgrade request is now held back until 60 seconds have
- passed since the last request of the same kind was handled. The time is
- kept in /run/dsiprouter-requests.<name>.done, where only root can
- write. The handler waits before it locks the other handlers, requests
- of the other kinds are handled in the meantime. A held back upgrade
- shows as ongoing in the GUI, the upgrade log says how long it waits.
- The log and the result of the last upgrade are replaced while the
- handler holds the lock, an upgrade that is still running keeps them.


---

[//]: # (END_SECTION ca11483e291a57feacdf412f8aab344652ce4709)
[//]: # (START_SECTION c4b5a724179c9364fd56df7951960f3b6a3e853f)
### Run upgrades from settings only root can change

> Commit: [c4b5a724179c9364fd56df7951960f3b6a3e853f](https://github.com/dOpensource/dsiprouter/commit/c4b5a724179c9364fd56df7951960f3b6a3e853f)  
> Date: Mon, 23 Nov 2026 13:13:36 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- The repo an upgrade is downloaded from and the installed version were
- read from the dsiprouter config, which the dsiprouter user owns. The new
- project files were cloned to /tmp/dsiprouter and run as root from there.
- - GIT_REPO_URL and GIT_RELEASE_URL move to /etc/dsiprouter/upgrade_settings.py,
- root owned and readable by the GUI; settings made in the dsiprouter
- config of a previous version are carried over once
- - the installed version is read from the root owned project files
- - the repo must be an https url and git is limited to the https transport
- - the project files are cloned to a directory only root can access


---

[//]: # (END_SECTION c4b5a724179c9364fd56df7951960f3b6a3e853f)
[//]: # (START_SECTION 6a4daba618fa4d57cfc22e437fe566c2fa13b5d1)
### Keep the backups root restores from out of reach of the dsiprouter user

> Commit: [6a4daba618fa4d57cfc22e437fe566c2fa13b5d1](https://github.com/dOpensource/dsiprouter/commit/6a4daba618fa4d57cfc22e437fe566c2fa13b5d1)  
> Date: Mon, 23 Nov 2026 13:13:36 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- /var/backups/dsiprouter holds what root restores later: the package
- sources and git hooks saved by the installer and the state saved before
- an upgrade, which is copied back over the system when the upgrade
- fails. The directory was owned by the dsiprouter user.
- It is now root owned and only accessible by root. What the directory
- held while the dsiprouter user could write to it is no longer restored:
- secureBackupsDir() moves it to untrusted.<random> inside the directory
- for the admin to review. This includes the system files saved by the
- install (package sources, DNS and network settings, motd), an uninstall
- does not put them back until they are moved back.
- The directory is secured before every command of the CLI, by the
- permissions update and by the v0.793 migration. A directory that is
- owned by root is not enough to keep its content, it can have been
- handed to root together with what was in it. The content is kept once
- /var/backups/dsiprouter.secured exists, which is created after the
- content was moved. A takeover that did not finish is started again by
- the next run.
- The GUI stores the backups it creates and receives in
- /var/lib/dsiprouter/gui-backups. The v0.793 migration no longer uses
- the backup directory passed to it, it creates one with a name that can
- not be predicted after securing the backups directory. It takes
- secureBackupsDir() from the dsip_lib.sh of the release, the installed
- version does not have it.
- The permissions update no longer changes the owner of the files in the
- backups directory. The state saved before an upgrade is restored with
- the owners it was saved with, they were replaced by one owner for all
- of the files.


---

[//]: # (END_SECTION 6a4daba618fa4d57cfc22e437fe566c2fa13b5d1)
[//]: # (START_SECTION f646168b15bbbcecaf0f939d1beb466ae14b4aaa)
### Set file modes in the trees of the dsiprouter user as that user

> Commit: [f646168b15bbbcecaf0f939d1beb466ae14b4aaa](https://github.com/dOpensource/dsiprouter/commit/f646168b15bbbcecaf0f939d1beb466ae14b4aaa)  
> Date: Mon, 23 Nov 2026 13:13:35 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- updatePermissions runs as root when kamailio, nginx and dsiprouter
- start. It ran chmod 644 on an unquoted list of file names found in the
- STIR/SHAKEN certs directory, which the dsiprouter user owns: a file
- named "x /etc/shadow" made /etc/shadow world readable. The recursive
- chmods followed links the owner could place in its trees.
- Modes inside those trees are now set by a process running as the
- dsiprouter user.


---

[//]: # (END_SECTION f646168b15bbbcecaf0f939d1beb466ae14b4aaa)
[//]: # (START_SECTION 214f6c24997d9616719259c315add72e168799e6)
### nginx: only root can change the sites that are loaded

> Commit: [214f6c24997d9616719259c315add72e168799e6](https://github.com/dOpensource/dsiprouter/commit/214f6c24997d9616719259c315add72e168799e6)  
> Date: Mon, 23 Nov 2026 13:13:35 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- /etc/nginx/sites-enabled was writable by the dsiprouter group (the
- dsiprouter, nginx and kamailio users) so the FusionPBX sync could write
- the phone provisioning site. The nginx master process runs as root and
- loads every site in that directory.
- The sites directories are now root owned. The FusionPBX sync requests
- the provisioning site with the list of its servers, the request handler
- generates the site from the servers that are valid hostnames or
- addresses, checks it with nginx -t and puts the previous site back when
- nginx refuses it. A site written by a previous version is replaced by
- one generated from its server list.


---

[//]: # (END_SECTION 214f6c24997d9616719259c315add72e168799e6)
[//]: # (START_SECTION 9ea1482be9a071afec40612b4157706e44c8acbb)
### Replace the sudoers rules of the GUI with request queues

> Commit: [9ea1482be9a071afec40612b4157706e44c8acbb](https://github.com/dOpensource/dsiprouter/commit/9ea1482be9a071afec40612b4157706e44c8acbb)  
> Date: Mon, 23 Nov 2026 13:13:35 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- The dsiprouter user could run "dsiprouter upgrade *" and the other CLI
- commands as root with its environment kept, which made it root.
- No sudoers file is installed any more. The v0.793 migration removes the
- one of the installed version and puts it back when the upgrade fails,
- the install and uninstall of this release do not know the file.
- Backup and restore no longer need root. For a restart and an upgrade
- the GUI writes one line to a FIFO that systemd creates and only the
- dsiprouter user can write to (dsip-request-*.socket). systemd starts a
- fixed command as root (dsiprouter handlerequest <name>) that validates
- the line: the word restart, or a release tag. Handlers run one at a
- time, requests made during a restart or an upgrade are dropped.
- The GUI learns that a request is being handled from the runtime
- directory of the handler unit, the upgrade log and result are written
- to /var/log/dsiprouter. Until release selection is added the GUI
- requests the latest release, the release is no longer taken from the
- form.


---

[//]: # (END_SECTION 9ea1482be9a071afec40612b4157706e44c8acbb)
[//]: # (START_SECTION 48e9e83d6cbb116f8480d42f83ec97d8cad1211b)
### Backup and restore the kamailio DB from the GUI without root

> Commit: [48e9e83d6cbb116f8480d42f83ec97d8cad1211b](https://github.com/dOpensource/dsiprouter/commit/48e9e83d6cbb116f8480d42f83ec97d8cad1211b)  
> Date: Mon, 23 Nov 2026 13:13:34 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- The GUI ran the root CLI to dump and restore the database. The restore
- fed the uploaded file to the mysql client as the DB root user, client
- commands in the file (\! system source) ran programs as root and the
- SQL in it could change any database.
- - the GUI dumps and restores with the kamailio DB credentials, as the
- dsiprouter user (util/kamdb_backup.py), a restore can only change the
- kamailio DB
- - the kamailio DB user is allowed to read stored routine definitions,
- which the dump needs (installer, setcredentials and the v0.793
- migration)
- - the client runs in sandbox mode, clients without it refuse a backup
- that contains client commands; the CLI restore does the same


---

[//]: # (END_SECTION 48e9e83d6cbb116f8480d42f83ec97d8cad1211b)
[//]: # (START_SECTION 6c0c0db44d71db4a35493542040bb6dbc4d6c0ae)
### Run code that loads the dsiprouter config as the owner of the config

> Commit: [6c0c0db44d71db4a35493542040bb6dbc4d6c0ae](https://github.com/dOpensource/dsiprouter/commit/6c0c0db44d71db4a35493542040bb6dbc4d6c0ae)  
> Date: Mon, 23 Nov 2026 13:13:35 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- The root CLI imported /etc/dsiprouter/gui/settings.py into python (license
- checks, syncing settings, generating the private key). The file is owned
- by the dsiprouter user, so that user could run code as root.
- Commands that import the config now run as the owner of the config
- directory (withConfigOwner). The private key is generated without python
- and a license file to import is passed on stdin.


---

[//]: # (END_SECTION 6c0c0db44d71db4a35493542040bb6dbc4d6c0ae)
[//]: # (START_SECTION 0e63cd55cb9c15f69f952941e04d10c591b9bd56)
### kamtls: parse the TLS config in linear time and validate profile values

> Commit: [0e63cd55cb9c15f69f952941e04d10c591b9bd56](https://github.com/dOpensource/dsiprouter/commit/0e63cd55cb9c15f69f952941e04d10c591b9bd56)  
> Date: Mon, 23 Nov 2026 13:13:34 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- The custom TLS profiles of kamailio were read and changed with regular
- expressions built from request values:
- - looking up a profile by domain backtracked without bound, updating a
- certificate of an existing domain never returned
- - deleting a profile used the domain as a pattern, a domain of .* removed
- every profile
- - domain, ip, port and server name mode were written to the config as
- given, a value with a line break added arbitrary settings
- The config is now parsed line by line with a size limit, values are
- validated before a profile is written (IPv6 zone ids are refused, they
- can hold any character), adding a profile replaces an existing one for
- the domain and changes are made under a file lock.


---

[//]: # (END_SECTION 0e63cd55cb9c15f69f952941e04d10c591b9bd56)
[//]: # (START_SECTION 506433b55f4ba3b418a67810116191d7c1bfede6)
### Validate certificate domains before they are used in file paths

> Commit: [506433b55f4ba3b418a67810116191d7c1bfede6](https://github.com/dOpensource/dsiprouter/commit/506433b55f4ba3b418a67810116191d7c1bfede6)  
> Date: Mon, 23 Nov 2026 13:13:34 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- The domain of the certificate create, upload and delete API routes was
- used to build paths under the certs directory without any validation,
- so a domain such as ../../x wrote or removed files outside of it.
- Domains must now be valid hostnames (RFC 1123). Deleting a certificate
- with an invalid domain still removes its DB row and TLS profile, but
- never touches the filesystem.


---

[//]: # (END_SECTION 506433b55f4ba3b418a67810116191d7c1bfede6)
[//]: # (START_SECTION 73f85e476c8d9e548a51184e735396d878c0c612)
### Restrict backup, restore, upgrade and certificate management by role

> Commit: [73f85e476c8d9e548a51184e735396d878c0c612](https://github.com/dOpensource/dsiprouter/commit/73f85e476c8d9e548a51184e735396d878c0c612)  
> Date: Mon, 23 Nov 2026 13:13:34 -0700  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- Any logged in user, including dsip_guest, could download and restore
- database backups, start an upgrade and manage certificates.
- - backup, restore and upgrade (pages and API routes) require dsip_admin
- - certificate routes require dsip_admin or dsip_engineer
- - the links to those pages are only shown to users that can use them
- - API token callers keep full access


---

[//]: # (END_SECTION 73f85e476c8d9e548a51184e735396d878c0c612)
[//]: # (START_SECTION 067ad00e53934ce03e0a80942fec991792d37543)
### Fixes: - dtfilter backward compatibility - Fixed sorting for CDR's - Make paging more stable

> Commit: [067ad00e53934ce03e0a80942fec991792d37543](https://github.com/dOpensource/dsiprouter/commit/067ad00e53934ce03e0a80942fec991792d37543)  
> Date: Wed, 18 Nov 2026 03:30:19 +0000  
> Author: Mack Hendricks (mack@dopensource.com)  
> Committer: Mack Hendricks (mack@dopensource.com)  
> Signed:   




---

[//]: # (END_SECTION 067ad00e53934ce03e0a80942fec991792d37543)
[//]: # (START_SECTION bb337d4a61c103046f7b6639ae8a3be429828a35)
### Added support for to and from date/time filters

> Commit: [bb337d4a61c103046f7b6639ae8a3be429828a35](https://github.com/dOpensource/dsiprouter/commit/bb337d4a61c103046f7b6639ae8a3be429828a35)  
> Date: Wed, 18 Nov 2026 03:10:32 +0000  
> Author: Mack Hendricks (mack@dopensource.com)  
> Committer: Mack Hendricks (mack@dopensource.com)  
> Signed:   




---

[//]: # (END_SECTION bb337d4a61c103046f7b6639ae8a3be429828a35)
[//]: # (START_SECTION ae6620daa6df111b62f9f7252aba098a31d728c1)
### Require authentication on the /api/v1/auth/user endpoints

> Commit: [ae6620daa6df111b62f9f7252aba098a31d728c1](https://github.com/dOpensource/dsiprouter/commit/ae6620daa6df111b62f9f7252aba098a31d728c1)  
> Date: Tue, 10 Nov 2026 16:37:30 +0000  
> Author: Bryan Campbell (bryan@xbigtech.com)  
> Committer: Mack Hendricks (mack@dopensource.com)  
> Signed:   


- The list, get, update and delete user routes never had @api_security
- (it was commented out or missing since the user API was added), so
- anyone could list users, change any user's password or roles, or delete
- users without logging in.
- Restore @api_security on all of them and only let admins manage users
- through a GUI session, matching the admin-only Users page. API token
- callers keep full access like the rest of the API. Adds Playwright tests
- for logged out (401), engineer and guest (403) and admin access.


---

[//]: # (END_SECTION ae6620daa6df111b62f9f7252aba098a31d728c1)
[//]: # (START_SECTION 67f11396bef2c96a6b66242eeeabae1a74e80a56)
### Require authentication on the /api/v1/auth/user endpoints

> Commit: [67f11396bef2c96a6b66242eeeabae1a74e80a56](https://github.com/dOpensource/dsiprouter/commit/67f11396bef2c96a6b66242eeeabae1a74e80a56)  
> Date: Tue, 10 Nov 2026 16:37:30 +0000  
> Author: Bryan Campbell (bryan@xbigtech.com)  
> Committer: Bryan Campbell (bryan@xbigtech.com)  
> Signed:   


- The list, get, update and delete user routes never had @api_security
- (it was commented out or missing since the user API was added), so
- anyone could list users, change any user's password or roles, or delete
- users without logging in.
- Restore @api_security on all of them and only let admins manage users
- through a GUI session, matching the admin-only Users page. API token
- callers keep full access like the rest of the API. Adds Playwright tests
- for logged out (401), engineer and guest (403) and admin access.


---

[//]: # (END_SECTION 67f11396bef2c96a6b66242eeeabae1a74e80a56)
[//]: # (START_SECTION 331c3773024861e34b8caf0f248ec6e9cb7f2dfb)
### Add hardforwarding support to the inbound routing API

> Commit: [331c3773024861e34b8caf0f248ec6e9cb7f2dfb](https://github.com/dOpensource/dsiprouter/commit/331c3773024861e34b8caf0f248ec6e9cb7f2dfb)  
> Date: Mon, 26 Oct 2026 16:52:31 +0000  
> Author: root (root@rtpmonitoring.dsiprouter.net)  
> Committer: root (root@rtpmonitoring.dsiprouter.net)  
> Signed:   




---

[//]: # (END_SECTION 331c3773024861e34b8caf0f248ec6e9cb7f2dfb)
[//]: # (START_SECTION 42d0b4be8857fc07910474a94d30d19490ce79fd)
### fix(cloud): keep cloud-init on debian 13 images and harden image build

> Commit: [42d0b4be8857fc07910474a94d30d19490ce79fd](https://github.com/dOpensource/dsiprouter/commit/42d0b4be8857fc07910474a94d30d19490ce79fd)  
> Date: Tue, 20 Oct 2026 13:52:19 -0600  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- - rebuild cloud-init without the firewalld conflict and hold it
- - patch sysinit ordering cycle for cloud-init-network.service
- - pre-snapshot: unattended apt, keep cloud-init, dhcp fallback, sshd config for OpenSSH 10
- - add chroot-diag.sh, split build scripts into image/instance install


---

[//]: # (END_SECTION 42d0b4be8857fc07910474a94d30d19490ce79fd)
[//]: # (START_SECTION cf1765637f4d7d5469f4c79c0eb669228d3077fd)
### fix(dnsmasq): stop debian networking from orphaning AWS image interfaces

> Commit: [cf1765637f4d7d5469f4c79c0eb669228d3077fd](https://github.com/dOpensource/dsiprouter/commit/cf1765637f4d7d5469f4c79c0eb669228d3077fd)  
> Date: Sat, 17 Oct 2026 17:44:34 -0600  
> Author: Tyler Moore (tmoore@goflyball.com)  
> Committer: Tyler Moore (tmoore@goflyball.com)  
> Signed: Tyler Moore (General Signing Key) <tmoore@goflyball.com>  


- Only treat interfaces NetworkManager is actively connecting/connected
- (excluding "connected (externally)") as NM-managed in networkd-pre.sh and
- networking-pre.sh. Interfaces left "disconnected" by no-auto-default now
- fall through to systemd-networkd DHCP instead of being excluded from every
- manager.
- Narrow cleanNetworkConfigs in pre-snapshot.sh to remove only cloud-init's
- build-time network files so 98-docker.network and 99-dsiprouter.network
- survive in the image.


---

[//]: # (END_SECTION cf1765637f4d7d5469f4c79c0eb669228d3077fd)
[//]: # (START_SECTION f215951dc9d63736f340a28da7fda788bd3eee4b)
### Bump jinja2 from 3.1.3 to 3.1.6 in /gui

> Commit: [f215951dc9d63736f340a28da7fda788bd3eee4b](https://github.com/dOpensource/dsiprouter/commit/f215951dc9d63736f340a28da7fda788bd3eee4b)  
> Date: Thu, 6 Mar 2025 03:32:34 +0000  
> Author: dependabot[bot] (49699333+dependabot[bot]@users.noreply.github.com)  
> Committer: GitHub (noreply@github.com)  
> Signed:   


- Bumps [jinja2](https://github.com/pallets/jinja) from 3.1.3 to 3.1.6.
- - [Release notes](https://github.com/pallets/jinja/releases)
- - [Changelog](https://github.com/pallets/jinja/blob/main/CHANGES.rst)
- - [Commits](https://github.com/pallets/jinja/compare/3.1.3...3.1.6)
- ---
- updated-dependencies:
- - dependency-name: jinja2
- dependency-type: direct:production
- ...
- Signed-off-by: dependabot[bot] <support@github.com>


---

[//]: # (END_SECTION f215951dc9d63736f340a28da7fda788bd3eee4b)

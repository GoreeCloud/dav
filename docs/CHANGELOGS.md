# Changes

There is no release yet.

## January 1, 2027

- **DAV Admin lets somebody in.** People who wait stand on top of the list under People. "Let someone in" shows who waits, and how somebody gets that far when nobody does. The administrator sets the name that the family sees, lets the person in, or turns them away.
- When something goes wrong while a window of DAV Admin is open, the message lies on top of it. Before, it was dimmed behind the window.
- **An administrator can let somebody in over the network.** A person who has an account at GoreeCloud Identity signs in with DAV Connect. DAV refuses them as before, but remembers that they knocked. The administrator lets them in, with an empty calendar and address book of their own, or turns them away. The tool on the server can do the same (`waiting`, `let-in`, `turn-away`).
- **Nobody gets the account of somebody else this way.** People can change their username at Identity, so DAV never goes by it. Whoever comes back gets their own account again, and nobody else can have it. An account name that stands for an administrator can only be given on the server itself.
- `dav-admin SETTINGS remove-person` also ends the person's access to the calendars of others, as DAV Admin already did.
- **A contact or event that is too large is refused as too large.** One item can have 1 MiB. Before, the server answered as if somebody else had changed it, so an app asked to try again, or DAV Connect asked which of two versions is right ([33](https://github.com/GoreeCloud/dav/issues/33)).
- Calling a person something new no longer counts the old name towards the storage limit.
- Updating keeps what is there, and the version before still works with the updated data.

## December 27, 2026

- **DAV Connect notices a change on the phone itself,** in case Android is slow to tell it. In a day of observation ten of eleven changes were on the server after one to two minutes, but one took an hour, because Android put it off. Something that cannot be sent yet is not tried again and again.

## December 26, 2026

- **The server can be managed over the network,** as the base for DAV Admin. An administrator sees who may do what, gives and withdraws access, makes calendars, withdraws devices, takes people out and goes back in time. It is off until the settings on the server name an administrator with `administrators` under `[identity]`, and it needs a recent sign-in with GoreeCloud Identity.
- **DAV Admin can be used.** It shows in one table who may see what, and changes it with a tap. It makes calendars, withdraws devices, and takes a calendar back in time after showing what would change. It works on a computer and a phone, in light and dark, and can be installed like an app. The server shows it when the settings name a key for it with `page_key_file`. It is not released.
- **DAV Admin and DAV Connect are white with yellow and black,** in light and in dark, with new icons for DAV, DAV Connect and DAV Admin. In DAV Connect this covers every screen, both widgets and the app icon.
- **DAV Connect says who shares a calendar,** such as "Shared by Anna", and which of one's own calendars others can change.
- **A conflict says whose change the other one was.** It names the person, or one's own other device. The devices of others are not told. Changes from before this update have no name.
- When a calendar app does not write down when an entry was changed, the conflict shows when the change reached the server. Both versions stand at the same height.
- **Something changed during a sync no longer stops that sync.** It finishes, and one more follows. Before, it began again, and the list of what came and went could miss an entry. Nothing was lost.
- **After a restart of the phone the app syncs within minutes.** If the server cannot be reached at that moment, such as when a private network starts later than the phone, it tries again after a minute and then less and less often. Before, the next look could be almost two hours later.
- The server answers both questions for a signed-in device, and only about calendars that it may read. An administrator can say what people are called with `dav-admin SETTINGS call PERSON NAME`; without that it is the account name. DAV gets no names from GoreeCloud Identity.
- `dav-admin SETTINGS changes` shows which person and device made each change.
- Updating keeps what is there, on the server and in the app.

## December 25, 2026

- **Apps find calendars that others share.** A calendar or address book of somebody else shows up among the person's own as soon as the administrator gives the permission, in every calendar app and without a setting. It is gone when the permission ends. This also works for somebody who has no calendar of their own.
- A guest changes the entries of a shared calendar, but not its name or color, because those are the same for everybody.
- **DAV Connect ran on a real phone for the first time,** with made-up data. It was signed in with a device password. Events went both ways, also after being offline. Four faults showed that a simulated phone does not have, and all are corrected:
  - A change on the phone could wait up to half an hour before it was sent. Now it takes less than a minute.
  - The keyboard covered the field for the device password, and "Next" on the keyboard did nothing.
  - When the app ended on the last page of the setup, the setup began again.
  - The app asked GoreeCloud Identity for permissions that it does not offer, so signing in there would have failed.
- **DAV Connect has its screens:** signing in, a setup in three steps, the main screen, conflicts, activity, settings with the profile, support, three tips and two widgets, in light and dark. It can be built and used, but it is not released.
- **When two versions of an event differ,** the app shows both side by side and asks which one is right.
- The person chooses how often the app looks for changes, from every 15 minutes to only on demand.
- The app sends a notification only when it needs a decision or a new sign-in, and never says what an event or a contact is called.
- Screenshots start blocked, because the screens show names of family members. The person can change it.
- **Signing in works inside DAV Connect.** The person signs in with GoreeCloud Identity in the phone's own browser. The app then gets a password for this phone only, keeps it encrypted, and gives the sign-in back. A device password can also be typed in.
- **It syncs by itself:** every hour, and a few seconds after something changes on the phone. Only calendars and address books that the person chose come to the phone.
- **Nothing gets lost on the way out.** Turning a calendar off or signing out sends unsent changes first, and stops when that is not possible. A calendar that the server no longer shows stays on the phone, only to read.
- A phone can check and withdraw its own password at the server, also while Identity is down.
- The server can tell apps where people sign in, by the standard RFC 9728. This is off until the administrator sets the address.
- The parts that the app reuses no longer write addresses of events and people into the phone's log.
- **DAV Connect can sync.** Its engine brings a calendar or an address book of Android and the server to the same state, also after being offline. There are no screens yet, so it cannot be installed.
- **It never drops a change in silence.** When something changed on two devices, both versions are kept until the person decides: this one, the other one, or both as two events.
- The engine also notices a deletion that meets a change, a lost answer, and an edit during the sync itself.

## December 24, 2026

- **DAV Connect has started.** The part of DAVx5 that the Android app reuses is built and tested here, with our fix for events with unusual time zone names.
- **Going back:** the administrator takes a calendar, an address book or one item back to an earlier moment with a command. It shows what would change first, and it can be undone.
- Fixed: items with accented letters in their file name were refused, and one item with a name such as `123@example.com.ics` stopped every restore of its calendar.
- **The server keeps the old version of every change** before it changes, moves or deletes an item, encrypted and also when it is killed. If that is not possible, the change is refused. Old versions end after 365 days, or as many as the settings say.
- The administrator can list the latest changes of a calendar.
- A whole calendar or address book can go back to an earlier state. A preview lists every change first, and the whole restore can be undone.
- The development container now holds the whole DAV server instead of only the engine. Without settings it does not start.
- **HTTPS in front is tested.** An independent calendar app syncs two devices through Caddy. This found two mistakes, both fixed: an item could not be moved to another calendar at an ordinary HTTPS address, and the engine's profile for Apple devices asked for a connection without encryption.
- **A complete copy of the server** can be made while it runs, checked, and restored to an empty computer. Calendars, permissions, device passwords and earlier versions come back, and phones go on from where they were.
- Removing a person withdraws all their devices and the link to GoreeCloud Identity in one step.
- **DAV runs as a server.** It listens only on its own computer, for a web server with HTTPS in front of it. Slow, large and confusing requests are bounded or refused, and its log names nobody.
- **An independent calendar app works.** vdirsyncer finds the calendars by itself and syncs two devices, with changes, deletions, conflicts, a device that only reads and a withdrawn one.
- An administrator's tool prepares the server, makes calendars, and gives and withdraws permissions and device passwords.
- An item may have at most 1 MiB, because the history cannot keep larger ones.
- **Sign-in with GoreeCloud Identity** for one task: a person lists, creates and withdraws the passwords of their own devices. DAV asks Identity about every sign-in and never makes an account by itself. Tested with a made-up Identity; there is no page or app for it yet.
- Permissions are given to a person. A device never has more than its person, and a newly shared calendar works on all of that person's devices.
- **Every request is checked.** Each device signs in with a password of its own, made by DAV, and the family permissions decide what it may do. Withdrawing either one works from the next request on. Apps cannot create, replace or delete a whole calendar.
- Restores are tested with power cuts on a recorded disk. No cut left a half-restored collection or a wrong note.
- A whole calendar or address book is restored in one step: all of it or nothing. Other devices never see it half done, and a crash cannot leave it half done either. It replaces the restore that wrote one item after another.
- Restores work for up to 10,000 items and 64 MiB instead of 64 items and 8 MiB.
- An event that was moved to another name is noticed in the preview and not copied.
- A restore can no longer be overtaken by its own late write. A new part in front of the storage engine, the write fence, lets a noted write through once, and only while its note is open. A server without the fence is refused before anything is noted or written.
- Every restore leaves a lasting, encrypted note before it writes. After a crash the note names the item to check, and no other restore of that item can start until someone settles it. Settling only reads the item.

## December 23, 2026

- **Security:** the engine is Radicale 3.9.4 instead of 3.9.3. Three problems in the older version were confirmed by our own tests: some stored password hashes worked as the password itself, a hidden line break could add an unchecked property, and a repeat rule that never advances was accepted.
- The engine uses the released vobject 0.9.12 instead of an unreleased 1.0.0. Contacts in the newer vCard 4.0 format are not supported for now.
- One item can go back to an earlier version, with an undo.
- One deleted item can come back, only when the server itself says that it is gone.
- The development container is built on Alpine and checked from the inside.
- First public source. Development before this date happened in private.

## December 14 and 15, 2026

- First tools for encrypted history, conflict records, mass-deletion protection, family permissions, export and diagnostics.

---
Internal document revision: rev.25. Last edited: 2027-01-02T00:14:00Z.

# Haushalt

A tool for one person on a Mac: it shows on a wall planner in the browser what
is due at home (maintenance, inspection dates, cancellation deadlines) and puts
reminders into Apple Reminders. The page itself is in German.

It runs on macOS only.

## Using it

Some names below are what macOS shows. Where your Mac is set to German it shows
the German name, otherwise the English one; both are given.

The commands are typed into **Terminal**: in Finder, open **Programme** →
**Dienstprogramme** → **Terminal** (Applications → Utilities → Terminal). Paste a
command and press Return. They assume that the program lies in the folder
`devloop-test-aj` directly in your home folder. If it lies somewhere else, write
that folder instead of `~/devloop-test-aj`.

### Before the first start

- [Homebrew](https://brew.sh), and with it Python 3.14: `brew install python@3.14`
- Apple's Command Line Tools: `xcode-select --install`
- The Mac is signed in to iCloud, with **Erinnerungen** (Reminders) and
  **iCloud Drive** switched on.
- The program's folder is there. On a new Mac, fetch it from GitHub:
  `cd ~ && git clone https://github.com/jayjay-create/devloop-test-aj.git`

### Start it with your own data

    python3.14 ~/devloop-test-aj/haushalt/install.py

This is needed once. It

1. builds a small helper program that talks to Reminders,
2. asks macOS for access to your reminders,
3. sets the program up to start by itself when you log in, and starts it,
4. puts the file **Haushalt** (`Haushalt.webloc`) on your **Schreibtisch**
   (Desktop).

At step 2, the first time, macOS asks you whether access to your reminders is allowed. Allow it.
The explanation the program gives macOS for that question is, in German:
"Haushalt legt Erinnerungen in seiner eigenen Liste an und pflegt sie."
("Haushalt creates reminders in its own list and looks after them.") If you do
not allow it, the installation stops and says so. You can then allow it under
**Systemeinstellungen** → **Datenschutz & Sicherheit** → **Erinnerungen**
(System Settings → Privacy & Security → Reminders) and run the command again.

The command ends with **Fertig** (done) once it has seen that the program it
started is running. Where something fails, it says what failed and what to do;
after that, run it again. Running it again is safe: it does not touch your
entries.

You start with an empty planner and type in your own entries. If you have used
the tool before and want your earlier entries, read
[Getting your entries back from the copy](#getting-your-entries-back-from-the-copy)
first.

### Day to day

Open the page, either way:

- **With the mouse:** double-click **Haushalt** on the Desktop.
- **In Terminal:** `open http://127.0.0.1:8737/`

On the page:

- **Ersten Eintrag anlegen**, later **Neuer Eintrag**, adds a maintenance job
  (**Wartung**), an inspection date (**Prüftermin**) or a cancellation deadline
  (**Kündigungsfrist**). **Speichern** saves it.
- The four tiles show the next dates, the planner the next twelve months. Red is
  overdue, yellow is due within 14 days.
- Click an entry to tick it off (**Abhaken**), change it (**Speichern**) or
  delete it (**Löschen**). A contract you have cancelled you end with
  **Gekündigt**.

In Reminders:

- The program keeps a list of its own, **Haushalt (Tool)**, in your iCloud
  account, so that it reaches your iPhone too.
- Ticking a reminder there counts like **Abhaken**. The program takes it over
  within five minutes while the Mac is on and you are logged in, or at the next
  time it is.
- A reminder you delete without ticking it is created again. To get rid of it,
  tick it or delete the entry on the page.
- Once a month one reminder says that the program runs and what is due next. If
  it stays away, open the page.
- The program changes and deletes no reminder but its own.

Trouble shows as a message at the top of the page. Where there is something for
you to do, the message says it. **Die Datendatei ist nicht lesbar** (the data
file cannot be read) does not: then get your entries back from the copy, as
described under
[Getting your entries back from the copy](#getting-your-entries-back-from-the-copy).

### End it

Closing the browser window does not end the program; it keeps reminding. Both
ways to end it are Terminal commands.

Stop it until you next log in:

    python3.14 ~/devloop-test-aj/haushalt/install.py --stop

To start it again at once, run the installation command again.

Remove it, so that it no longer starts:

    python3.14 ~/devloop-test-aj/haushalt/install.py --uninstall

This removes the automatic start, the helper program and the file on the
Desktop. Your entries, their copy, the list in Reminders and the program's folder
stay.

### Where the program and your data lie

| What | Where | On GitHub? |
|---|---|---|
| The program | the folder `~/devloop-test-aj` | yes, `jayjay-create/devloop-test-aj` |
| Your entries | `~/Library/Application Support/Haushalt/data.json` | no |
| The copy of your entries | **iCloud Drive** → folder **Haushalt** → `data.json` | no |
| What the program reports when something fails | `~/Library/Logs/Haushalt.log` | no |

GitHub holds the program only, never your entries.

The copy is renewed after every change. Where that fails, the page says so; your
change is saved on the Mac all the same.

One copy is left as it is: one that holds entries and was not made from the data
now on this Mac, for instance on a new Mac, or after the data file was lost. The
page says so, and nothing is copied until you have either got the entries back
(below) or renamed the file in iCloud Drive.

To see the folder of your entries:

- **With the mouse:** in Finder, choose **Gehe zu** → **Gehe zum Ordner …** (Go
  → Go to Folder…) and type `~/Library/Application Support/Haushalt`.
- **In Terminal:** `open ~/"Library/Application Support/Haushalt"`

The program starts from its folder. If you move or rename that folder, or after
you have fetched a newer version into it, run the installation command again,
with the folder where it is now.

### Getting your entries back from the copy

For a new Mac, or where the entries on the Mac are lost or cannot be read. The
copy takes the place of what is on the Mac, so entries you have typed in since
then are gone afterwards. Stop the program first, with the command under
[End it](#end-it) (on a new Mac there is nothing to stop yet). Then copy the file
back, either way. If a file `data.json` that you want to keep is already on the
Mac, rename it before.

**With the mouse:** in Finder, open **iCloud Drive** → **Haushalt** and copy
`data.json` (menu **Bearbeiten** → Edit). Choose **Gehe zu** → **Gehe zum Ordner …**
(Go → Go to Folder…), type `~/Library/Application Support`, open the folder
**Haushalt** there, or create it with that name, and paste the file into it. If
Finder asks whether to replace a file that is already there, replace it. Then run
the installation command again, in Terminal:

    python3.14 ~/devloop-test-aj/haushalt/install.py

**In Terminal:**

    mkdir -p ~/"Library/Application Support/Haushalt"
    cp ~/"Library/Mobile Documents/com~apple~CloudDocs/Haushalt/data.json" ~/"Library/Application Support/Haushalt/data.json"
    python3.14 ~/devloop-test-aj/haushalt/install.py

### Changing the program

A change begins with `/devloop:start-work` in the program's folder. It asks what
the change is to be. In Terminal:

    cd ~/devloop-test-aj && claude

then type `/devloop:start-work`.

## For development

How to run it by hand and how to check it:
[docs/agents/environment.md](docs/agents/environment.md).

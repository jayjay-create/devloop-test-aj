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

You start with an empty planner and type in your own entries. Where one of the
steps fails, the command says which and what to do; after that, run it again.
Running it again is safe: it does not touch your entries.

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

If the page shows a message at the top, it says what to do.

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

To see the folder of your entries:

- **With the mouse:** in Finder, choose **Gehe zu** → **Gehe zum Ordner …** (Go
  → Go to Folder…) and type `~/Library/Application Support/Haushalt`.
- **In Terminal:** `open ~/"Library/Application Support/Haushalt"`

The program starts from its folder. If you move or rename that folder, or after
you have fetched a newer version into it, run the installation command again,
with the folder where it is now.

### Getting your entries back from the copy

For a new Mac, or where the entries on the Mac are lost. Do this **before** you
add or change anything on the page: every change renews the copy from what is on
the Mac. Stop the program (on a new Mac there is nothing to stop yet). Then copy
the file back, either way.

**With the mouse:** in Finder, open **iCloud Drive** → **Haushalt** and copy
`data.json` (menu **Bearbeiten** → Edit). Choose **Gehe zu** → **Gehe zum Ordner …**
(Go → Go to Folder…), type `~/Library/Application Support`, open the folder
**Haushalt** there, or create it with that name, and paste the file into it.

**In Terminal:**

    mkdir -p ~/"Library/Application Support/Haushalt"
    cp ~/"Library/Mobile Documents/com~apple~CloudDocs/Haushalt/data.json" ~/"Library/Application Support/Haushalt/data.json"

and run the installation command.

### Changing the program

A change begins with `/devloop:start-work` in the program's folder. It asks what
the change is to be. In Terminal:

    cd ~/devloop-test-aj && claude

then type `/devloop:start-work`.

## For development

How to run it by hand and how to check it:
[docs/agents/environment.md](docs/agents/environment.md).

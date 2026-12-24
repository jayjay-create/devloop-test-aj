<!-- devloop: 0.242.0 508737215 -->
# Coding rules

The rules of this project beyond what a tool enforces.

- Text a user typed that cannot be read is refused with a message about that
  field, never replaced by a default.
- A message that refuses a value because of a limit names every limit.
- A date a user types is refused when its year is below 1900: a two-digit year
  otherwise arrives as a year of the first century.
- While a write started by the page is running, the same control starts no
  second one.
- The second click of a double click does nothing on a control the first one may
  have moved: the list redraws in between.
- A button's label never breaks inside a word, at any window width.
- No action of the page discards what is typed into an open form, except the one
  that closes it.
- No write of the tool loses text the user can edit outside of it.
- A rule the Swift helper enforces has a check on the helper itself, not only on
  the stand-in.
- A stored entry the person has not ended stays reachable from the page, also
  when none of its dates is open, so it can be changed or deleted.
- Whether a change to an entry altered its dates is decided by the dates it
  yields, not by the typed fields.
- A page test for a text or field the person must see asserts that it is
  visible: a check of its text or value also passes on a hidden element.
- A date, a count or a default value the page shows is never cut off, at any
  window width; only free text the person typed may be shortened.
- A decoration on the page, a line, a strip or a marker, is never drawn over
  text or over another mark that carries meaning.
- Where a region of the page scrolls sideways, its rows and their lines span the
  whole scrollable width.
- What is saved before an outside write holds no identifier and no remembered
  value of an object that write replaces: after a crash at any point the next run
  finds the new one.
- A guard against something that changes between reading and writing has a test
  that makes the change in between.
- A message about something that keeps the tool from doing its work says what the
  person does about it.
- A redraw the person did not cause keeps the scroll position, replaces no control
  that has not changed, and shows the current values in whatever is open without
  touching typed text.
- When what a stored record stands for changes, nothing saved for its former state
  is read as evidence about the new one.
- Each condition that keeps the tool from removing or forgetting an item it wrote
  has a test that goes red without it.
- A read that fails is not answered as if the thing did not exist.
- While a pointer button is down, the page draws nothing on its own.
- A backup copy that holds entries is never replaced by data that began from a
  missing or unreadable data file.
- A test of what a run of the server must not do builds the household with
  reminders, as the server started at login has them.
- A guard test that exempts a file holds that file to what it may do by its
  syntax tree or at run time, not by matching spellings.
- A start is reported as done only once it was read that the started program
  runs.
- Two messages on the page never share a line, and a command the person is to
  type stands on its own.
- A guard that stands before or behind another one has a test case that only it
  stops.
- A test that expects a refusal asserts what tells it apart from the other
  refusals with the same code, so that lost or unreadable input does not pass it.

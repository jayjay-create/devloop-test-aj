// One request as JSON on stdin, one answer as JSON on stdout, then it exits.
// It has no operation that removes or renames a list, and none that removes
// more than one reminder. Only haushalt/bridge_eventkit.py starts it.

import EventKit
import Foundation

let store = EKEventStore()

/// Whether the text is a marker and nothing else.
func isMarker(_ text: String) -> Bool {
    text.range(of: "^haushalt-tool://r/[A-Za-z0-9_-]+$", options: .regularExpression)
        == text.startIndex..<text.endIndex
}

struct Refusal: Error {
    let code: String
    var message = ""
}

func formatter(_ format: String) -> DateFormatter {
    let formatter = DateFormatter()
    formatter.locale = Locale(identifier: "en_US_POSIX")
    formatter.calendar = Calendar(identifier: .gregorian)
    formatter.dateFormat = format
    return formatter
}

let minute = formatter("yyyy-MM-dd'T'HH:mm")
let day = formatter("yyyy-MM-dd")

func text(_ request: [String: Any], _ key: String) throws -> String {
    guard let value = request[key] as? String else {
        throw Refusal(code: "bad_request", message: "\(key) is missing")
    }
    return value
}

func list(_ request: [String: Any]) throws -> EKCalendar {
    guard let found = store.calendar(withIdentifier: try text(request, "list")),
        found.allowedEntityTypes.contains(.reminder)
    else { throw Refusal(code: "no_list") }
    return found
}

/// The check right before writing: the item is in the given list and is the
/// reminder of the given marker.
func ownItem(_ request: [String: Any], marker: String) throws -> EKReminder {
    let given = try list(request)
    let identifier = try text(request, "item")
    guard let item = store.calendarItem(withIdentifier: identifier) as? EKReminder else {
        throw Refusal(code: "missing")
    }
    let notes = (item.notes ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    let lastLine = notes.components(separatedBy: .newlines).last ?? ""
    // The URL decides: the notes are typed into, so their last line counts only
    // where the URL is no marker.
    let url = item.url?.absoluteString ?? ""
    let named = isMarker(url) ? url : lastLine.trimmingCharacters(in: .whitespaces)
    guard item.calendar.calendarIdentifier == given.calendarIdentifier, named == marker
    else { throw Refusal(code: "not_owned") }
    return item
}

func requestedMarker(_ request: [String: Any]) throws -> String {
    let marker = try text(request, "marker")
    guard isMarker(marker) else {
        throw Refusal(code: "bad_request", message: "not a marker of this tool")
    }
    return marker
}

func requestAccess() throws -> [String: Any] {
    let done = DispatchSemaphore(value: 0)
    var granted = false
    var failure: Error?
    store.requestFullAccessToReminders { answer, error in
        granted = answer
        failure = error
        done.signal()
    }
    done.wait()
    if let failure {
        throw Refusal(code: "failed", message: failure.localizedDescription)
    }
    return ["granted": granted]
}

/// The list is found by its stored identifier only, never by name or content.
func ensureList(_ request: [String: Any]) throws -> [String: Any] {
    if let identifier = request["id"] as? String,
        let found = store.calendar(withIdentifier: identifier),
        found.allowedEntityTypes.contains(.reminder)
    {
        return ["id": found.calendarIdentifier]
    }
    let title = try text(request, "title")
    guard
        let account = store.sources.first(where: {
            $0.sourceType == .calDAV && $0.title == "iCloud"
        })
    else { throw Refusal(code: "no_account", message: "no iCloud account") }
    let created = EKCalendar(for: .reminder, eventStore: store)
    created.title = title
    created.source = account
    try store.saveCalendar(created, commit: true)
    return ["id": created.calendarIdentifier]
}

func fetch(_ request: [String: Any]) throws -> [String: Any] {
    let given = try list(request)
    let done = DispatchSemaphore(value: 0)
    var fetched: [EKReminder]?
    store.fetchReminders(matching: store.predicateForReminders(in: [given])) { found in
        fetched = found
        done.signal()
    }
    // No answer must never look like an empty list.
    guard done.wait(timeout: .now() + 30) == .success, let fetched else {
        throw Refusal(code: "failed", message: "Reminders did not answer")
    }
    let items = fetched.map { item -> [String: Any] in
        let due = item.dueDateComponents.flatMap { Calendar(identifier: .gregorian).date(from: $0) }
        return [
            "id": item.calendarItemIdentifier,
            "list": item.calendar.calendarIdentifier,
            "title": item.title ?? "",
            "url": item.url?.absoluteString ?? NSNull(),
            "notes": item.notes ?? "",
            "due": due.map { minute.string(from: $0) } ?? NSNull(),
            "completed": item.isCompleted,
            "completed_on": item.completionDate.map { day.string(from: $0) } ?? NSNull(),
        ]
    }
    return ["items": items]
}

/// Changes the fields the request holds; without "item" it creates a reminder.
func save(_ request: [String: Any]) throws -> [String: Any] {
    let marker = try requestedMarker(request)
    let item: EKReminder
    let notes = request["notes"] as? String
    if let notes, notes.components(separatedBy: .newlines).last != marker {
        throw Refusal(code: "bad_request", message: "the marker is not the last line")
    }
    if request["item"] is String {
        item = try ownItem(request, marker: marker)
    } else {
        item = EKReminder(eventStore: store)
        item.calendar = try list(request)
        _ = try text(request, "title")
        _ = try text(request, "due")
    }
    if let title = request["title"] as? String { item.title = title }
    // An address the user put there stays.
    if item.url == nil || isMarker(item.url!.absoluteString) {
        item.url = URL(string: marker)
    }
    if let notes { item.notes = notes }
    if let due = request["due"] as? String {
        guard let date = minute.date(from: due) else {
            throw Refusal(code: "bad_request", message: "due is not a time")
        }
        var parts = Calendar(identifier: .gregorian).dateComponents(
            [.year, .month, .day, .hour, .minute], from: date)
        parts.calendar = Calendar(identifier: .gregorian)
        parts.timeZone = TimeZone.current
        item.dueDateComponents = parts
        item.alarms = [EKAlarm(absoluteDate: date)]
    }
    if let completed = request["completed"] as? Bool, completed != item.isCompleted {
        item.isCompleted = completed
    }
    try store.save(item, commit: true)
    return ["id": item.calendarItemIdentifier]
}

func remove(_ request: [String: Any]) throws -> [String: Any] {
    let item = try ownItem(request, marker: try requestedMarker(request))
    try store.remove(item, commit: true)
    return [:]
}

func answer(_ request: [String: Any]) throws -> [String: Any] {
    let operations = [
        "ensure_list": ensureList, "fetch": fetch, "save": save, "remove": remove,
    ]
    let name = try text(request, "op")
    if name == "request_access" { return try requestAccess() }
    guard let operation = operations[name] else {
        throw Refusal(code: "bad_request", message: "unknown op")
    }
    // Only request_access may bring up the prompt of macOS.
    guard EKEventStore.authorizationStatus(for: .reminder) == .fullAccess else {
        throw Refusal(code: "no_access")
    }
    return try operation(request)
}

var reply: [String: Any]
do {
    let input = FileHandle.standardInput.readDataToEndOfFile()
    guard let request = try? JSONSerialization.jsonObject(with: input) as? [String: Any] else {
        throw Refusal(code: "bad_request", message: "not a JSON object")
    }
    reply = try answer(request)
    reply["ok"] = true
} catch let refusal as Refusal {
    reply = ["ok": false, "error": refusal.code, "message": refusal.message]
} catch {
    reply = ["ok": false, "error": "failed", "message": error.localizedDescription]
}
FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: reply))

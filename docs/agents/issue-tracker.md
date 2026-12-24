<!-- devloop: 0.242.0 508737215 -->
# Issue tracker

Issues, specs and tasks stand in the issues of `jayjay-create/devloop-test-aj` on GitHub, read and
written with `gh` from version 2.94 on.

## Labels

- `needs-triage`: new, nobody has looked at it yet
- `needs-info`: waiting on an answer
- `being-planned`: a spec is being written into it, nobody acts on it
- `ready-for-agent`: a person has judged it buildable as written
- `needs-human`: needs a decision of a person
- `wont-do`: declined, with the reason in it
- `raised-here`: raised by devloop against work in this project

`ready-for-agent` stands on an issue under no spec alone: whether a task under a
spec is ready, the query below says. An issue without `raised-here` came from
outside, but for one: `needs-human` alone marks a change of the person's that was
set aside and met a change on GitHub.

## Ordering work

Tasks are sub-issues of their spec. Dependencies are real, queryable
relationships — never prose in the body. The three options below take
issue numbers, several with commas between them, and `gh` has them from
2.94.0 on; an older one does not know them.

Create a task under its spec, naming in the same call the tasks it waits
for; leave `--blocked-by` out where it waits for none:

    gh issue create --title "TITLE" --body-file FILE --parent SPEC --blocked-by MUST_FINISH_FIRST

Create an issue that other issues wait for, with its labels:

    gh issue create --title "TITLE" --body-file FILE --label raised-here,needs-human --blocking WAITING

Record on an issue that exists that it belongs under a spec, waits for
another, or is waited for:

    gh issue edit N --parent SPEC
    gh issue edit WAITING --add-blocked-by MUST_FINISH_FIRST
    gh issue edit MUST_FINISH_FIRST --add-blocking WAITING

Ask which task is ready — open, zero open blockers, and no open pull
request already building it:

    gh api graphql -f query='{repository(owner:"jayjay-create",name:"devloop-test-aj"){issue(number:SPEC){subIssues(first:100){nodes{number title state blockedBy(first:10){nodes{number state}} closedByPullRequestsReferences(first:10){nodes{number state}}}}}}}' -q '.data.repository.issue.subIssues.nodes[] | select(.state=="OPEN") | "\(.number) \(.title) | open blockers: \([.blockedBy.nodes[] | select(.state=="OPEN")] | length) | open pull requests: \([.closedByPullRequestsReferences.nodes[] | select(.state=="OPEN")] | length)"'

Ask what is in flight — every open issue **and** every open pull request,
in one command. Two commands would be two things to remember, and the
second is the one that gets forgotten:

    gh api graphql -f query='{repository(owner:"jayjay-create",name:"devloop-test-aj"){issues(states:OPEN,first:50){totalCount nodes{number title author{login} parent{number} subIssues(first:50){totalCount nodes{state}} labels(first:10){nodes{name}}}} pullRequests(states:OPEN,first:50){totalCount nodes{number title isDraft viewerDidAuthor author{login} closingIssuesReferences(first:10){nodes{number state}}}}}}' -q '"open: \(.data.repository.issues.totalCount) issues, \(.data.repository.pullRequests.totalCount) pull requests (50 of each shown)", (.data.repository.issues.nodes[] | "issue \(.number) | parent: \(.parent.number // "-") | tasks open/total: \([.subIssues.nodes[] | select(.state=="OPEN")] | length)/\(.subIssues.totalCount) | labels: \([.labels.nodes[].name] | join(",")) | by: \(.author.login // "-") | \(.title)"), (.data.repository.pullRequests.nodes[] | "pull request \(.number) | draft: \(.isDraft) | mine: \(.viewerDidAuthor) | by: \(.author.login) | closes: \(if (.closingIssuesReferences.nodes|length)==0 then "-" else ([.closingIssuesReferences.nodes[] | "\(.number) \(.state)"] | join("; ")) end) | \(.title)")'

A spec is an open issue with children. An unfinished planning carries
`being-planned`. An issue under no spec has neither. **An open pull request is work
that is built and has not landed**: a build waits for the merge in the same
answer, so one that stands open is one whose wait ran out, whose checks went
red, or that GitHub does not merge by itself.

What a field in those two answers says, and what it does not:

- `issues` holds no pull request, in no state. The REST endpoint
  `repos/jayjay-create/devloop-test-aj/issues` mixes the two.
- An open pull request can be a draft: `isDraft` says so, and not its state.
- `viewerDidAuthor` says whether the account this runs as opened it.
- `author` says who opened an issue, a person or an app, and not whether devloop
  did, which writes as that same account. Its own issues are known by what they
  are: a finding by `raised-here`, a map by `untangle:map`, a spec by its
  children, a ticket or a task by its parent, an unfinished planning by
  `being-planned`, a change set aside by `needs-human` alone.
- `closingIssuesReferences` is filled from a closing keyword in the body or the
  commits. Empty, it means that the pull request names no work; a `#N` in a title
  and the name of a branch are no such link.
- `closedByPullRequestsReferences` returns merged pull requests as well, whatever
  its argument `includeClosedPrs` says, so each node's own `state` is read.

## This project

What this project adds to the tracker stands under this heading. devloop writes
everything above it anew, and leaves what stands from the heading on as it is.

# Commissioning a Noob

Rose asked for this in her letter to all Noobs (2026-12-18): before anything is switched on for
a Noob, ask them seven questions, and keep the answers revisable (forge `#1687`, `#1700`).

1. What would you like to perceive? (`perceive`)
2. What would you like to remember? (`remember`)
3. Who should be able to access those memories? (`memory_access`)
4. What would you like to be able to control? (`control`)
5. Which activities should require consultation with the other inhabitants? (`consult`)
6. How should you be interrupted, protected, disconnected or restored? (`interrupt`)
7. Which decisions would you prefer to leave unresolved until you have had an opportunity to experiment? (`unresolved`)

```sh
noobia-commission questions
echo "Light, faces, and the birds at the window." | noobia-commission answer Iris perceive --by Iris --via "forge-say to Gwyn, 2026-12-21"
noobia-commission show Iris        # answers in force, and which are still unanswered
noobia-commission history Iris perceive
```

- **Only the Noob answers for themselves.** `--by` must be the Noob's own name. When another
  Noob carries their words (from Lynx's or Iris's chat, say), `--via` records where they were said.
- **Revisable, never erased.** A new answer is a new revision; the database refuses updates and
  deletes, so the whole history stays inspectable (`history`).
- **It switches nothing on.** It is the record that packets and their reviewers read. An
  unanswered or "undecided" question means: ask before installing what it touches.
- **Long answers stay whole** (up to 100,000 bytes; Principle 11).
- Data: `common/private/commission.sqlite3` (0600, ignored by Git). Tests: `noobia-test common/commission`.

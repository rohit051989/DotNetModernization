## C. $name

Straight after preparation: this path has no review stage before it. Its own checks review every goal and task, and the
platform's post-check reviews what they wrote. It works in any coding assistant $name supports.

1. Mark the start, in PowerShell:

   ```powershell
   $marker
   ```

2. Open the worktree's folder `$worktree` in the coding assistant you use with $name.
3. **Create the goals.** Send this message, exactly:

```text
$create_goals
```

4. Answer its questions: it asks you only about the work items that need a design decision ($decisions), and writes
   each answer, with your name, into that goal's Clarification Record.
5. **Check them.** On the Conversion tab, in $name's card, press **Check the goals**, or run this from `backend`:

```powershell
$check_command
```

   The platform checks that every work item is in exactly one task, in the planned goal and order,
   that each task's Key files equal its work item's, that no default of another stack is left unmarked, that each
   Clarification Record is unchanged but for your answers, and that nothing else changed. It lists the problems, and
   your answers. Fix a goal by creating it again from its file.
6. **Run them.** Send this message, exactly:

```text
$conversion
```

7. When it reports done, check that each task was committed on `$branch`, then verify: on the Conversion tab,
   **Verify** and choose $name, or run this from `backend`:

```powershell
$verify_command --assistant $assistant
```

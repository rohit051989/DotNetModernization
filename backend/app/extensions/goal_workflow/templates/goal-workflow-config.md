# Goal workflow configuration for this conversion

$note

## Developer

- email: (the person running the goals writes their own here; it is never generated)

## before_task

(none: the conversion's branch is never fetched, rebased or reset before a task)

## after_task

```powershell
$build
$test
```

Both must succeed, and every test that passed before must still pass. No coverage threshold.

## after_goal

(none)

## Exploratory testing

disabled

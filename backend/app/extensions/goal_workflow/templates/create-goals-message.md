For each file in `$goal_texts_dir/`, in name order:
1. Run `$command` with the file's full text as its argument, unchanged. Do not run a clarification step of your own: the Clarification Record in the text is binding. Ask me only the questions it marks unresolved, before writing those tasks, and write my answer, with my name, into that row's Resolution.
2. Note the folder it creates for the goal under `$goals_dir/`.
When every goal is created, write `$created` with the list [{"goalFile": <the goal file>, "directory": <its folder>}], in order, and nothing else.
Do not edit the requirement files, the goal files or `.goal-workflow.md`, and commit nothing. Do not change any decision, approach, file path or order the inputs give: if one looks wrong, tell me instead of changing it.
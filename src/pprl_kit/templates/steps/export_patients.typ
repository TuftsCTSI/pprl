== #step[$letter.] Export your patient file$covers

Prepare a script that writes $patients to your workspace, from the same records as your tables. This file is permanently deleted at the end of the project (step $step_end). It should contain the following columns:

#table(
  columns: 2,
  table.header([Column], [What it holds]),
$patient_columns
)

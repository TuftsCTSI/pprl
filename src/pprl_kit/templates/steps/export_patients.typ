== #step[$letter.] Export your patient file$covers

Prepare a script that exports your patients, from the same records as your tables, to a secure place outside your workspace, then copies the export to $patients in your workspace. The copy is permanently deleted at the end of the project (step $step_end).

Name each column below exactly as it is here. Other columns are ignored.

#table(
  columns: 2,
  table.header([Column], [What it holds]),
$patient_columns
)

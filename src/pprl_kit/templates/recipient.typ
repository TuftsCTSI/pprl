You are *the recipient* of $project: you receive the merged dataset of its sites, $sites, and move it to storage approved for it.

$part_process

$part_questions

$part_rules

$part_install

== #step[$step_workspace.] Create your workspace$pprl_workspace

$part_workspace

Save your invitation, $invitation, in the folder, open a terminal there, and run:

#cmd($init)

Run every later command in this folder.

== #step[$step_bundle.] Get your bundle$pprl_bundle

Send your public key, $key_out, to $contact by encrypted email. Save the bundle $contact_name sends back, $bundle, in your workspace.

== #step[$step_unpack.] Unpack the merged dataset$pprl_unpack

Save the merged dataset $contact_merge sends, $merged, in your workspace, then run:

#cmd("pprl unpack")

== #step[$step_store.] Store the merged dataset$pprl_store

Move the $merged_folder folder to the storage approved for the merged dataset, where it stays after the project ends, and tell $contact by encrypted email that it is stored.

== #step[$step_end.] At the end of the project$pprl_end

When $contact_name says that the process is complete, delete any files you shared or received, then run:

$part_destroy

Send your receipt to $contact_name by encrypted email.

$part_uninstall

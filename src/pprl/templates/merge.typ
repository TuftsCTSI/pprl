You are *the merge agent* of $project: you merge the tables of its sites, $sites, into one dataset for the recipient, $contact_recipient.

$part_process

Before the project, set up a secure channel with each site participant, and one with the recipient. Check with each that both have access.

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

== #step[$step_merge.] Merge the sites' tables$pprl_merge

Save each site's tables in your workspace:

$tables_received
Once every site's are in, run:

#cmd("pprl merge")

== #step[$step_send_merged.] Send the merged dataset$pprl_send_merged

Send $merged_out to $contact_recipient over your secure channel.

== #step[$step_end.] At the end of the project$pprl_end

When $contact_name says that the process is complete, delete any files you shared or received, and each channel you set up, then run:

$part_destroy

Send your receipt to $contact_name by encrypted email.

$part_uninstall

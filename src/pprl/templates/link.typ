You are *the link agent* of $project: you link the hashes of its sites, $sites, and send each site its linkage file.

$part_process

Before the project, set up a secure channel with each site participant. Check with each that both have access.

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

== #step[$step_link.] Link the sites' hashes$pprl_link

Save each site's hashes in your workspace:

$hashes_received
Once every site's are in, run:

#cmd("pprl link")

== #step[$step_send_linkage.] Send the linkage files$pprl_send_linkage

Send each over your secure channel with its site's participant:

#table(
  columns: 3,
  table.header([To], [Contact], [File]),
$linkage_sends
)

== #step[$step_end.] At the end of the project$pprl_end

When $contact_name says that the process is complete, delete any files you shared or received, and each channel you set up, then run:

$part_destroy

Send your receipt to $contact_name by encrypted email.

$part_uninstall

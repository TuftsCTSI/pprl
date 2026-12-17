You are *the coordinator* of $project: you choose its settings and prepare files for each role. Users may reach out to you for technical assistance during the process.

$part_process

Before the project, ask the link agent, $contact_link, to set up a secure channel with each site participant, and the merge agent, $contact_merge, to set up one with each site participant and one with the recipient, $contact_recipient. Each pair checks that both have access.

$part_rules

$part_install

== #step[$step_coordinator_workspace.] Your workspace and the project's settings$pprl_coordinator_workspace

$part_workspace

In it, write the project's settings to $project_file. Then run the following in the workspace:

#cmd($init)

== #step[$step_invite.] The invitations and the guides$pprl_invite

#cmd($invite)

Write $deployment_file beside $project_file, then run:

#cmd($guides)

== #step[$step_send_invitations.] Send the invitations and guides$pprl_send_invitations

Send each user their files by encrypted email:

#table(
  columns: 3,
  table.header([To], [Contact], [Files]),
$invitation_sends
)

== #step[$step_bundles.] The bundles$pprl_bundles

The other users will each set up their workspaces and send their public key by encrypted email. Put each key in your workspace and run:

#cmd($bundles)

Send each bundle by encrypted email:

#table(
  columns: 3,
  table.header([To], [Contact], [File]),
$bundle_sends
)

== #step[$step_coordinator_end.] At the end of the project$pprl_coordinator_end

When the recipient confirms that the merged dataset is stored, tell every role that the process is complete. Each user destroys their workspace and sends you the receipt. Once you have all receipts saved in your workspace, run:

#cmd($report)

This writes the final report, $report_file. Copy it for your records.

Delete any files you shared, then run:

$part_destroy

$part_uninstall

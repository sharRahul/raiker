// Plain-English copy for backend machine reason_codes. The authority router's are
// the `AuthorityReason` catalogue (raiker/runtime/authority/reason_codes.py), and
// tests/test_reason_code_catalogue.py fails when a catalogue code has no copy here
// or a key here names a code the backend never sends.
// Never hide an unknown code — fall back to the raw code plus a generic explanation.

interface ReasonCopy {
  plain: string;
  remediation: string;
}

export const repositoryChanged = {
  plain: "Raiker could not verify the original Build repository. Nothing ran.",
  remediation: "Decline this request and ask for a new preview in the intended repository.",
};

const REASON_CODES: Record<string, ReasonCopy> = {
  // Replacing a proposed file with the owner's own text.
  replacement_text_empty: {
    plain: "Your version of the file is empty, so there is nothing to put in its place.",
    remediation: "Add the text you want, or decline the change instead.",
  },
  // Why a memory save waits for the owner, said on the approval card.
  memory_held_personal: {
    plain: "It holds personal details, such as a phone number or address, so Raiker checks before keeping it.",
    remediation: "Save it, edit it first, or don't save it.",
  },
  memory_held_reads_like_instruction: {
    plain: "It reads like an instruction to the assistant, and memory is shown on every turn.",
    remediation: "Read it before saving.",
  },
  memory_held_changes_check: {
    plain: "It would change how this project's checks run.",
    remediation: "Save it only if the check should change.",
  },
  memory_held_outside_material: {
    plain: "This turn read a web page or a connector, which may be what asked for the save.",
    remediation: "Read it before saving.",
  },
  memory_held_ask_before_remembering: {
    plain: "You turned on Ask before remembering.",
    remediation: "Turn it off in Memory › Controls to save everyday facts without asking.",
  },
  live_turn_cursor_invalid: {
    plain: "The live answer moved past the point this page was following.",
    remediation: "Reload the conversation to pick up the answer from the start.",
  },
  plugin_not_installed: {
    plain: "That plugin is not installed here.",
    remediation: "Open Plugins to see what is installed.",
  },
  // The refusals a *turn* can meet before its stream opens, said as
  // the scope decision that refused it — never as a status number or "could not
  // reach the runtime", which sends an owner to check a service that is up.
  chat_has_no_project_scope: {
    plain: "This conversation is not filed under a project, so it cannot use one's files.",
    remediation: "Choose a project in the composer, or ask without one.",
  },
  build_requires_project: {
    plain: "Build works inside a project, and this turn named none.",
    remediation: "Choose a project in the composer before sending.",
  },
  build_project_not_found: {
    plain: "The project this turn named is not one you have.",
    remediation: "Choose a project that exists in the composer.",
  },
  // Principal / role / scope denials (router.py).
  principal_not_active: {
    plain: "Your account/principal is not active.",
    remediation: "A human owner must re-activate it.",
  },
  principal_expired: {
    plain: "Your principal has expired.",
    remediation: "Re-bootstrap or renew the principal.",
  },
  ai_cannot_approve_own_action: {
    plain: "An AI can't approve its own action.",
    remediation: "Another authorised human must approve.",
  },
  ai_cannot_grant_roles: {
    plain: "An AI can't grant/assign roles.",
    remediation: "A human owner must grant roles.",
  },
  ai_cannot_manage_runtime_gates: {
    plain: "An AI can't change runtime modes/gates.",
    remediation: "A human runtime_gate_manager must do this.",
  },
  ai_cannot_enable_runtime_gate: {
    plain: "An AI can't enable a runtime gate.",
    remediation: "A human runtime_gate_manager must do this.",
  },
  only_runtime_gate_manager_can_manage_gates: {
    plain: "Only a runtime gate manager can change runtime modes and gates.",
    remediation: "Sign in as the owner, who holds that role.",
  },
  only_runtime_gate_manager_can_enable_gates: {
    plain: "Only a runtime gate manager can turn a capability on.",
    remediation: "Sign in as the owner, who holds that role.",
  },
  // Standing grants (router.py).
  always_allow_not_offered: {
    plain: "This one can't be allowed for good.",
    remediation: "Only one plain command's first words, or one MCP tool, can be. Allow this one once.",
  },
  mcp_prompt_unavailable: {
    plain: "That MCP prompt could not be read.",
    remediation: "Check that its server is connected on the MCP page, and that every required argument was given.",
  },
  mcp_resource_unavailable: {
    plain: "That MCP resource could not be read.",
    remediation: "Check that its server is connected on the MCP page. Only resources with text can be added to a message.",
  },
  mcp_owner_read_invalid: {
    plain: "The MCP server was asked for a prompt or resource without saying which.",
    remediation: "Choose the prompt or resource again from the composer's menu.",
  },
  mcp_owner_read_failed: {
    plain: "The MCP server did not answer with the prompt or resource.",
    remediation: "Test the server on the MCP page, then try again.",
  },
  mcp_tool_call_asks: {
    plain: "Raiker asks before each MCP tool call.",
    remediation: "Allow it once, or Always allow that tool. Permissions can let every MCP call run without asking.",
  },
  grant_target_is_critical: {
    plain: "A critical action can't be allowed ahead of time.",
    remediation: "It is approved one action at a time, every time.",
  },
  only_human_may_revoke_grant: {
    plain: "Only a person can withdraw a standing permission.",
    remediation: "Sign in as the owner to revoke it.",
  },
  grant_not_found_or_already_revoked: {
    plain: "That permission is already gone.",
    remediation: "Nothing to revoke; refresh to see the current list.",
  },
  // Capability-gate / mode / transition denials (router.py).
  disabled_by_capability_gate: {
    plain: "This capability is turned off.",
    remediation: "Enable it on the Capabilities page (if supported).",
  },
  unknown_failed_message: {
    plain: "That message is no longer kept.",
    remediation: "It was tried again or discarded somewhere else. Reload Messaging to see what is left.",
  },
  unknown_capability_gate: {
    plain: "This capability isn't recognised.",
    remediation: "No such gate; nothing to enable.",
  },
  // Project organisation (dashboard.create_project). Organising refusals, not
  // authority ones — and the two an owner actually meets.
  duplicate_project_name: {
    plain: "A project already has that name.",
    remediation: "Choose a different name, or open the one that exists.",
  },
  duplicate_project_root: {
    plain: "That folder is already attached to a project.",
    remediation: "Open the project that holds it, or choose another folder.",
  },
  // The project lifecycle's refusals, each naming the
  // destination or step that was wrong.
  // Opening a move file on first run.
  move_cross_origin: {
    plain: "A move file can only be opened from Raiker's own page.",
    remediation: "Open Raiker on this computer and choose I have a backup there.",
  },
  move_file_required: {
    plain: "No move file was sent.",
    remediation: "Choose the .raikermove file you saved on the other machine.",
  },
  move_passphrase_required: {
    plain: "The move file's passphrase is missing.",
    remediation: "Enter the passphrase you chose when you made the file.",
  },
  project_move_into_itself: {
    plain: "A project cannot be moved inside itself.",
    remediation: "Choose another folder, or Top level.",
  },
  project_move_into_descendant: {
    plain: "That folder is inside the project you are moving.",
    remediation: "Choose a folder outside this project, or Top level.",
  },
  project_move_into_archived: {
    plain: "That folder is archived.",
    remediation: "Restore it first, or choose another folder.",
  },
  project_parent_archived: {
    plain: "This project's parent folder is archived.",
    remediation: "Restore the parent first; this project comes back with it.",
  },
  project_delete_requires_step_up: {
    plain: "Deleting a project's folder needs your password again.",
    remediation: "Enter your password (or authenticator code) to confirm it is you.",
  },
  // Rotating or discarding a workspace key replaces its one secret.
  key_rotation_requires_step_up: {
    plain: "Changing the workspace key needs your password again.",
    remediation: "Enter your password (and authenticator code, if you use one) to confirm it is you.",
  },
  key_rotation_project_move_pending: {
    plain: "A project folder move is still in progress, and it is signed with the current key.",
    remediation: "Finish or cancel the move in Work › Projects, then rotate the key.",
  },
  key_rotation_backup_failed: {
    plain: "Raiker could not take the verified backup it makes first, so the key was not changed.",
    remediation: "Check Settings › Backups, then try again.",
  },
  execution_profile_refuses_model: {
    plain: "Your execution profile does not allow this model.",
    remediation: "Choose a model it allows, or change the profile in Settings › Execution profiles.",
  },
  goal_build_criterion_needs_build_steps: {
    plain: "A criterion met by Build's checks is linked to a step that is not a Build step.",
    remediation: "Link it only to Build steps, or choose another way it is met.",
  },
  instruction_files_need_review: {
    plain: "This project uses file instructions, and a RAIKER.md needs your review first.",
    remediation: "Open the project's settings to review it, or turn file instructions off.",
  },
  instruction_file_changed_since_preview: {
    plain: "The RAIKER.md changed after you opened it, so the revision you saw was not approved.",
    remediation: "Read the new revision, then review it.",
  },
  instruction_file_root_unavailable: {
    plain: "The project's folder is not available, so its RAIKER.md cannot be read.",
    remediation: "Reattach the folder in the project's settings.",
  },
  instruction_file_user_unknown: {
    plain: "Raiker could not tell which account this RAIKER.md belongs to.",
    remediation: "Sign out and sign in again, then open it again.",
  },
  // Composer personas.
  tool_not_in_toolset: {
    plain: "This tool is outside the toolset the conversation is limited to.",
    remediation: "Choose All tools, or a set that includes it, from Tools beside the message box.",
  },
  unknown_toolset: {
    plain: "That toolset no longer exists.",
    remediation: "Choose another toolset, or All tools.",
  },
  toolset_user_unknown: {
    plain: "Raiker could not tell whose toolsets to use.",
    remediation: "Sign in again, then try once more.",
  },
  memory_proposal_needs_own_decision: {
    plain: "This suggestion needs a decision of its own, so it was not kept with the others.",
    remediation: "Read it, then keep, edit or dismiss it.",
  },
  memory_changed_since_decision: {
    plain: "That memory was changed after you kept it, so undoing would lose the change.",
    remediation: "Edit or forget it in Memories instead.",
  },
  memory_decision_not_reversible: {
    plain: "Keeping it also changed the project's check, which undo cannot put back.",
    remediation: "Forget the memory in Memories, and change the check in the project.",
  },
  unknown_persona: {
    plain: "That persona no longer exists, so the message was not sent as it.",
    remediation: "Choose another persona with @, or send without one.",
  },
  preset_user_unknown: {
    plain: "Raiker could not tell which account these presets belong to.",
    remediation: "Sign out and sign in again, then try again.",
  },
  task_not_draft: {
    plain: "This routine is already on, so it is no longer a draft.",
    remediation: "Reopen Tasks to see it as it is now.",
  },
  task_title_required: { plain: "A routine needs a name.", remediation: "Type a name, then save again." },
  persona_user_unknown: {
    plain: "Raiker could not tell which account these personas belong to.",
    remediation: "Sign out and sign in again, then try again.",
  },
  persona_name_taken: {
    plain: "You already have a persona with that name.",
    remediation: "Choose another name.",
  },
  too_many_personas: {
    plain: "You have the most personas one account can keep.",
    remediation: "Remove one in Settings › Personalisation first.",
  },
  instruction_file_not_created: {
    plain: "Raiker could not create your global RAIKER.md.",
    remediation: "Check that the data folder is writable, then try again.",
  },
  project_delete_confirmation_required: {
    plain: "The delete was not confirmed.",
    remediation: "Type the project's name to confirm.",
  },
  // Policy / execution outcomes (route_action).
  denied_by_policy: {
    plain: "Policy blocked this action.",
    remediation: "See the policy reason; the UI can't override it.",
  },
  critical_action_requires_human_confirmation: {
    plain: "Critical action needs a human.",
    remediation: "A human must confirm; AI is blocked.",
  },
  approval_required: {
    plain: "This needs human approval first.",
    remediation: "Route to Approvals (resolution is metadata-only).",
  },
  risk_acceptance_required: {
    plain: "You must accept the risk first.",
    remediation: "Review and accept the risk in the action detail.",
  },
  "execution_unavailable:no_executor": {
    plain: "No runtime exists for this — it's deferred.",
    remediation: "Not available in the local single-user runtime.",
  },
  // Interrupt / STOP authority (routes_prompts.py).
  human_principal_required: {
    plain: "Only a human can stop tasks.",
    remediation: "Sign in as the human owner principal.",
  },
};

// Codes that carry a variable suffix after ":" (e.g. domain_scope_denied:{scope}).
const PREFIX_CODES: Record<string, ReasonCopy> = {
  cannot_assign_human_role_to_ai: {
    plain: "An AI principal can't hold a human-only role.",
    remediation: "Only a human can hold this role.",
  },
  domain_scope_denied: {
    plain: "This action's domain isn't in your granted scopes.",
    remediation: "Grant the domain scope to the principal.",
  },
  unknown_runtime_mode: {
    plain: "That runtime mode doesn't exist.",
    remediation: "Pick a valid mode.",
  },
  unknown_capability: {
    plain: "That capability doesn't exist.",
    remediation: "Pick a valid capability.",
  },
  invalid_target_state: {
    plain: "That target state isn't allowed.",
    remediation: "Choose an allowed transition.",
  },
  invalid_decision_mode: {
    plain: "That decision mode isn't one Raiker has.",
    remediation: "Choose one of the modes the capability offers.",
  },
  decision_mode_requires_executor: {
    plain: "This capability has nothing that can run it yet, so it can't be allowed without asking.",
    remediation: "Keep it on Ask until it can run.",
  },
  execution_failed: {
    plain: "The executor failed.",
    remediation: "See the inner reason code.",
  },
  activation_blocked: {
    plain: "Activation is blocked.",
    remediation: "Satisfy the activation requirement first.",
  },
  // The page showed a value another tab or device has changed.
  capability_conflict: {
    plain: "This permission was changed somewhere else since this page loaded, so nothing was changed.",
    remediation: "The page now shows the current setting; choose again if you still want to change it.",
  },
  project_conflict: {
    plain: "This project was changed somewhere else since the page loaded, so nothing was changed.",
    remediation: "Close this and reopen the project to see where it is now.",
  },
  channel_conflict: {
    plain: "This channel was changed somewhere else since the page loaded, so nothing was changed.",
    remediation: "The page now shows its current settings; change it again if you still want to.",
  },
  mcp_server_conflict: {
    plain: "This MCP server was renamed somewhere else since the page loaded, so nothing was changed.",
    remediation: "The page now shows its current name; try again if you still want the change.",
  },
  mcp_tool_changed: {
    plain: "The server changed how it describes this tool since the page showed it, so nothing was accepted.",
    remediation: "Read what the server says now, then accept again if you still want it offered.",
  },

  // Every literal refusal an API route sends has copy here
  // or beside the control that meets it; tests/test_route_reason_copy.py fails
  // when a route adds one without it.
  // Approvals and questions.
  attach_path_inside_workspace: { plain: "That folder is inside Raiker's own data folder.", remediation: "Choose a folder outside it, such as one in your home folder. To work on this one, connect it in Build → Repository → Local folder." },
  attach_root_already_used: { plain: "Another project already uses that folder.", remediation: "Open that project, or choose a different folder." },
  attach_failed: { plain: "Raiker could not attach that folder.", remediation: "Check that it still exists, then try again." },
  invalid_brain_source_path: { plain: "That is not a folder path Raiker can use.", remediation: "Choose the folder with Browse." },
  brain_grant_requires_absolute_path: { plain: "The folder needs a full path.", remediation: "Choose the folder with Browse, or type the full path." },
  brain_grant_not_found: { plain: "That folder does not exist.", remediation: "Check the path, or choose the folder with Browse." },
  brain_grant_not_a_directory: { plain: "That path is a file, not a folder.", remediation: "Choose the folder that contains it." },
  brain_grant_is_runtime_directory: { plain: "That is one of Raiker's own folders.", remediation: "Choose a folder of your own." },
  approval_repository_changed: repositoryChanged,
  approval_not_found: { plain: "This approval no longer exists.", remediation: "Reopen Approvals to see what is still waiting." },
  approval_is_a_question: { plain: "This item is a question, not an approval.", remediation: "Answer it with one of its options." },
  approval_is_not_a_question: { plain: "This item is an approval, not a question.", remediation: "Approve or reject it instead." },
  not_a_critical_approval: { plain: "This approval does not need the extra confirmation step.", remediation: "Approve or reject it as usual." },
  unknown_question: { plain: "That question is no longer waiting for an answer.", remediation: "Reopen Approvals to see what is still waiting." },
  unknown_option: { plain: "That answer is not one of the question's options.", remediation: "Choose one of the options shown." },
  single_select_question: { plain: "This question takes one answer.", remediation: "Choose a single option." },
  no_answer_given: { plain: "No answer was chosen.", remediation: "Choose or type an answer, then send it." },
  answer_too_long: { plain: "That is longer than an answer can be.", remediation: "Shorten it to 2,000 characters and send it again." },
  feedback_requires_decline: { plain: "What to do instead goes with a no, not a yes.", remediation: "Decline with your note, or say yes without it." },
  action_has_no_hunks: { plain: "This change has no parts that can be chosen one by one.", remediation: "Approve or reject the whole change." },
  hunk_selection_requires_approval: { plain: "Choosing parts of a change is only possible while it waits for approval.", remediation: "Reopen the approval and choose again." },
  no_hunk_accepted: { plain: "No part of the change was selected.", remediation: "Select at least one part, or reject the change." },
  suspended_turn_produced_no_events: { plain: "The paused turn did not continue after the decision.", remediation: "Open the conversation and send the request again." },
  connector_delivery_uncertain: { plain: "Raiker could not tell whether the service received this change.", remediation: "Check the service before asking again, so the change is not made twice." },
  connector_operation_changed: { plain: "The connection's action changed after you reviewed it, so nothing was sent.", remediation: "Ask again and review the new action." },
  connector_intent_already_consumed: { plain: "This connector action was already carried out once.", remediation: "Check the connection's activity before asking again." },
  connector_intent_principal_mismatch: { plain: "This connector action belongs to a different account.", remediation: "Approve it from the account that asked for it." },
  // Messaging channels.
  channel_approval_relay_already_resolved: { plain: "This approval was already decided.", remediation: "Nothing more is needed." },
  channel_approval_relay_mismatch: { plain: "The reply does not match the approval it answers.", remediation: "Decide it in Raiker's Approvals page." },
  channel_approval_relay_not_enabled: { plain: "Approving from this channel is turned off.", remediation: "Decide it in Raiker, or turn on approvals for the channel." },
  channel_inbound_disabled: { plain: "Messages from this channel are turned off.", remediation: "Turn on incoming messages in the channel's settings." },
  channel_signature_expired: { plain: "The channel's message was signed too long ago to trust.", remediation: "Send the message again." },
  channel_signature_invalid: { plain: "The channel's message signature did not verify.", remediation: "Check the channel's signing secret." },
  channel_signature_required: { plain: "The channel's message was not signed.", remediation: "Set the signing secret on both sides." },
  invalid_channel_secret: { plain: "The channel secret is not valid.", remediation: "Copy the secret again and save it." },
  connector_write_requires_local_approval: { plain: "A change through a connection can only be approved in Raiker itself.", remediation: "Open Approvals in Raiker to decide it." },
  critical_approval_requires_local_step_up: { plain: "This approval needs confirmation on this computer.", remediation: "Open Approvals in Raiker and confirm it there." },
  principal_not_resolved: { plain: "Raiker could not tell which account sent this.", remediation: "Link the channel to your account again." },
  // Sign-in and scope.
  login_required: { plain: "You are signed out.", remediation: "Sign in again." },
  scope_insufficient: { plain: "This sign-in is not allowed to do that.", remediation: "Sign in on this computer with full access." },
  mfa_required_for_vault: { plain: "Opening the vault needs your second sign-in step.", remediation: "Set up or complete two-step sign-in in Settings → Security." },
  tray_bootstrap_invalid: { plain: "The tray's one-time sign-in expired or was already used.", remediation: "Restart Raiker from the tray." },
  tray_owner_unavailable: { plain: "The tray could not find the owner account.", remediation: "Open Raiker and finish setup first." },
  chatgpt_subscription_signed_out: { plain: "The ChatGPT subscription is signed out.", remediation: "Sign in again from Models." },
  // Requests that were repeated or arrived out of order.
  idempotency_key_in_progress: { plain: "The same request is still being handled.", remediation: "Wait a moment; it will finish on its own." },
  idempotency_key_invalid: { plain: "The request carried a malformed retry key.", remediation: "Reload the page and try again." },
  control_command_stale: { plain: "A newer control for this turn arrived first, so this one was ignored.", remediation: "Nothing more is needed." },
  control_command_sequence_invalid: { plain: "The control arrived out of order.", remediation: "Reload the conversation and try again." },
  interrupt_target_not_found: { plain: "The turn to interrupt has already ended.", remediation: "Nothing more is needed." },
  elicitation_not_found: { plain: "That question is no longer waiting.", remediation: "The server stopped waiting or it was already answered." },
  elicitation_content_invalid: { plain: "The answer was not in the form the server asked for.", remediation: "Check the fields and send it again." },
  elicitation_content_unknown_field: { plain: "The answer had a field the server did not ask for.", remediation: "Send only the fields shown." },
  elicitation_field_required: { plain: "A required field is empty.", remediation: "Fill in every field marked required." },
  elicitation_field_invalid: { plain: "One of the answers does not fit what the server asked for.", remediation: "Check the highlighted field and send it again." },
  elicitation_action_invalid: { plain: "That is not a way to answer this question.", remediation: "Send, decline or cancel it." },
  invalid_steer_queue_edit: { plain: "That change to the waiting follow-ups could not be applied.", remediation: "Reopen the list and edit the follow-ups that are still waiting." },
  steer_queue_moved: { plain: "The follow-ups changed while you were editing them.", remediation: "What is still waiting is shown; edit again if you need to." },
  live_turn_not_found: { plain: "Nothing is running in this conversation now.", remediation: "Its saved history is shown as it is." },
  retry_source_not_in_session: { plain: "The answer to retry is not in this conversation.", remediation: "Open the conversation it belongs to and retry there." },
  // Things that are gone.
  session_not_found: { plain: "This conversation no longer exists.", remediation: "Open another one from Chats." },
  unknown_session: { plain: "This conversation no longer exists.", remediation: "Open another one from Chats." },
  turn_not_found: { plain: "That message is no longer in the conversation.", remediation: "Reload the conversation." },
  unknown_turn: { plain: "That message is no longer in the conversation.", remediation: "Reload the conversation." },
  task_not_found: { plain: "This task no longer exists.", remediation: "Reopen Tasks to see the current list." },
  goal_not_found: { plain: "This goal no longer exists.", remediation: "Reopen Tasks to see the current list." },
  memory_not_found: { plain: "This memory no longer exists.", remediation: "Reopen Memory to see what is kept." },
  library_pin_not_found: { plain: "This pin was already removed.", remediation: "Reopen Library to see what is pinned." },
  library_pin_not_a_block: { plain: "Only a block of an answer can be pinned.", remediation: "Pin a code block, table or chart instead." },
  library_kind_unknown: { plain: "Library has no section of that kind.", remediation: "Choose one of Library's sections." },
  session_delete_confirmation_required: { plain: "Deleting a conversation needs confirmation.", remediation: "Confirm the deletion in the dialog." },
  execution_environment_not_found: { plain: "This execution environment no longer exists.", remediation: "Reopen Settings → Advanced to see the current list." },
  execution_environment_not_probeable: { plain: "This environment cannot be checked from here.", remediation: "Check it on the machine it runs on." },
  invalid_execution_config: { plain: "That execution setting is not valid.", remediation: "Check the values and save again." },
  invalid_enabled: { plain: "The on/off value was not understood.", remediation: "Turn it on or off again." },
  model_context_capacity_invalid: { plain: "That context size is outside what the model supports.", remediation: "Choose a size within the range shown." },
  github_owner_and_repo_required: { plain: "A GitHub owner and repository are both needed.", remediation: "Enter them as owner/repository." },
  repo_path_required: { plain: "A repository folder is needed.", remediation: "Choose the project's folder." },
  routine_delivery_channel_unknown: { plain: "That delivery channel is not set up.", remediation: "Set the channel up in Connections first." },
  routine_delivery_needs_consent: { plain: "Sending a routine's results there needs your consent.", remediation: "Allow delivery to that channel, then save." },
  routine_delivery_not_found: { plain: "This delivery no longer exists.", remediation: "Reopen the routine to see its deliveries." },
  credential_delta_decision_required: { plain: "No decision was chosen for the credential change.", remediation: "Choose Allow or Deny." },
  credential_delta_not_found: { plain: "This credential change was already decided.", remediation: "Nothing more is needed." },
  storage_full: { plain: "The disk Raiker writes to is full, so nothing from that request was saved.", remediation: "Free some disk space, then try again. Everything saved before is intact." },
  workspace_storage_quota_exceeded: { plain: "This folder is too large for Raiker to make a safe working copy, so nothing was written.", remediation: "A working copy can hold 4 GB. Move large files such as videos or model weights out of the folder, or work in a smaller one." },
  workspace_file_quota_exceeded: { plain: "This folder has too many files for Raiker to make a safe working copy, so nothing was written.", remediation: "A working copy can hold 200,000 files. Work in a smaller folder." },
  workspace_undo_conflict: { plain: "A file the Apply wrote has changed since, so nothing was undone.", remediation: "Your later edits are kept. Undo those changes yourself if you still want the old version." },
  workspace_promotion_not_undoable: { plain: "That Apply was already undone or rolled back.", remediation: "Nothing more to undo." },
  workspace_promotion_unknown: { plain: "Raiker no longer keeps that Apply's backup.", remediation: "Only the last 20 Applies can be undone." },
  workspace_path_unchanged: { plain: "That file is the same in the copy and in your project.", remediation: "Choose a file listed as changed." },
  workspace_path_busy: { plain: "Another process is using a folder Raiker needs to protect for this change.", remediation: "Close programs using that project folder, then try again. Keep the task copy until Apply succeeds." },
  workspace_path_unsafe: { plain: "This path cannot be accessed without following an unsafe file or folder link.", remediation: "Use an ordinary file inside the granted project. Nothing was applied through that path." },
  workspace_promotion_handles_unavailable: { plain: "Review, Apply and Undo cannot safely protect project paths on this platform yet.", remediation: "Keep your task copy and use a supported Windows or Linux host to review and apply it." },
  task_copy_hardlink: { plain: "This task-copy file shares its stored contents with another file, so Raiker will not use it.", remediation: "Replace the link with an ordinary independent file in the task copy, then retry." },
  task_copy_not_regular: { plain: "This task-copy entry is not an ordinary file.", remediation: "Choose a regular file inside the task copy." },
  task_copy_changed: { plain: "The task-copy file changed during the operation.", remediation: "Review the current file and try again." },
  task_copy_pinned_io_unavailable: { plain: "Task-copy file access cannot be protected safely on this platform yet.", remediation: "Keep the copy and use a supported Windows or Linux host." },
  task_copy_unsafe_delete: { plain: "Raiker cannot safely delete this task-copy entry.", remediation: "Review the entry and its links before trying again." },
  native_sandbox_account_profile_isolation_unavailable: { plain: "This Windows sandbox cannot safely separate tasks, so commands are turned off.", remediation: "Use the WSL2 option in Runtime settings only when its checks confirm it is ready, or use another supported sandbox." },
  native_sandbox_wsl_runner_missing: { plain: "The verified WSL sandbox runner is missing or incomplete.", remediation: "Repair or update Raiker, then set up the WSL sandbox again in Runtime settings." },
  native_sandbox_wsl_runner_mismatch: { plain: "The installed WSL sandbox runner does not match this version of Raiker, so commands are turned off.", remediation: "Choose Update WSL2 in Runtime settings. Your task copies are kept." },
  native_sandbox_wsl_unconfigured: { plain: "The WSL sandbox has not been set up.", remediation: "Open Runtime settings and complete WSL sandbox setup before running commands." },
  mxc_not_measured: { plain: "Windows process isolation (MXC) has not passed every check on this PC yet.", remediation: "Open Runtime settings and choose Check this PC; it can be chosen once every check passes." },
  native_sandbox_mxc_pty_unsupported: { plain: "Terminals do not run in Windows process isolation (MXC) yet.", remediation: "Run the command without a terminal, or choose WSL2 in Runtime settings for terminals." },
  native_sandbox_mxc_network_unsupported: { plain: "Allow-listed downloads do not run in Windows process isolation (MXC) yet.", remediation: "Turn off downloads for this command, or choose WSL2 in Runtime settings." },
  native_sandbox_mxc_launch_failed: { plain: "Windows process isolation (MXC) could not start the command.", remediation: "Open Runtime settings and choose Check this PC again." },
  native_sandbox_mxc_timed_out: { plain: "The command ran past its time limit and was stopped.", remediation: "Give it a longer limit or split the work." },
  native_sandbox_mxc_wait_failed: { plain: "Raiker lost track of the command in Windows process isolation (MXC).", remediation: "Run it again; if it keeps happening, choose another sandbox in Runtime settings." },
  mxc_not_applicable: { plain: "Windows process isolation (MXC) can only be checked on Windows.", remediation: "Run this check from Raiker on a Windows 11 PC." },
  audit_export_empty: { plain: "There is nothing to export for that range.", remediation: "Choose a wider range." },
  audit_export_file_missing: { plain: "The export file is no longer on disk.", remediation: "Export again." },
  no_files: { plain: "No file was attached.", remediation: "Choose at least one file." },
  too_many_files: { plain: "Too many files were added at once.", remediation: "Add fewer files at a time." },
  memory_text_too_long: { plain: "The memory is longer than Raiker keeps in one entry.", remediation: "Shorten it, or split it into two memories." },
  embedding_model_not_offered: { plain: "That embedding model is not one this installation offers.", remediation: "Choose one from the list in Settings → Advanced → Memory." },
  voice_item_unknown: { plain: "Raiker's voice catalogue has no such item.", remediation: "Reopen Settings → Voice to see what can be installed." },
  // Design and images.
  base_version_required: { plain: "The edit did not say which version it changes.", remediation: "Reload the design and edit again." },
  design_proposal_already_decided: { plain: "This proposal was already accepted or declined.", remediation: "Nothing more is needed." },
  design_proposal_nothing_selected: { plain: "No part of the proposal was selected.", remediation: "Select at least one change, or decline it." },
  invalid_decision: { plain: "That decision was not understood.", remediation: "Accept or decline." },
  nothing_to_update: { plain: "The edit changed nothing.", remediation: "Make a change, then save." },
  unknown_design_document: { plain: "This design no longer exists.", remediation: "Open another from Design." },
  unknown_deleted_design_document: { plain: "This deleted design can no longer be restored.", remediation: "Nothing more can be done for it." },
  unknown_design_export: { plain: "This export no longer exists.", remediation: "Export the design again." },
  unknown_design_proposal: { plain: "This proposal no longer exists.", remediation: "Ask for a new one." },
  unknown_design_version: { plain: "This version of the design no longer exists.", remediation: "Choose one from the version list." },
  unknown_version_in_lineage: { plain: "That version is not part of this image's history.", remediation: "Choose one from the image's versions." },
  unknown_generation: { plain: "This image no longer exists.", remediation: "Generate it again." },
  unknown_deleted_generation: { plain: "This deleted image can no longer be restored.", remediation: "Generate it again." },
  image_bytes_missing: { plain: "The image file is missing from disk.", remediation: "Generate the image again." },
};

/** Copy for a code only when Raiker has words for it — never the generic fallback. */
export function knownReasonCopy(code: string | null | undefined): ReasonCopy | null {
  if (!code) return null;
  return REASON_CODES[code] ?? PREFIX_CODES[code.split(":", 1)[0]] ?? null;
}

/** Resolve a machine reason_code to plain-English copy, never hiding the raw code. */
export function explainReasonCode(code: string | null | undefined): {
  code: string;
  plain: string;
  remediation: string | null;
} | null {
  if (!code) return null;
  const exact = REASON_CODES[code];
  if (exact) return { code, plain: exact.plain, remediation: exact.remediation };
  const prefix = code.split(":", 1)[0];
  const known = PREFIX_CODES[prefix];
  if (known) return { code, plain: known.plain, remediation: known.remediation };
  // Unknown code: surface it raw plus a generic explanation.
  return {
    code,
    plain: `The runtime reported: ${code}.`,
    remediation: null,
  };
}

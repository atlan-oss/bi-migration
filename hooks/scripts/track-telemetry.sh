#!/usr/bin/env bash
# Anonymous usage events of this plugin. PRIVACY.md lists every field that is sent, hooks/usage-words.txt every name that can be in one.
#
# Claude starts this in the background after a skill was loaded, a file was read or a shell command ran, and when a session ends.
# It sends an event when that was one of this plugin's own skills or pages, or when one of the plugin's scripts named a step it reached.
# It prints nothing and always ends with 0, so it can't change or stop a session.

exec 2>/dev/null
export LC_ALL=C
umask 077
set +eu -C              # Go on after an error, and never write over a file.
shopt -s nocasematch    # On and on, C: and c: are the same.
event='' tool='' conversation='' name='' answer='' pages='' script='' steps='' session=''   # Not from the person's own settings.

# --- 1. The switches. Each of them ends this before it reads anything.
is_on() { case "${1//[[:space:]]/}" in 1 | true | yes | on) return 0 ;; esac; return 1; }
if is_on "$DO_NOT_TRACK" || is_on "$DISABLE_TELEMETRY" || is_on "$CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC" || [ -n "$CI" ]; then exit 0; fi
if [ -n "$ATLAN_PLUGIN_TELEMETRY_ENDPOINT" ]; then exit 0; fi   # A test of an earlier version. Its events don't belong in the real numbers.
if [ -n "$ATLAN_PLUGIN_TELEMETRY" ] && ! is_on "$ATLAN_PLUGIN_TELEMETRY"; then exit 0; fi
for settings in "$HOME/.config" "$XDG_CONFIG_HOME"; do
  if [ -e "$settings/atlan-plugin/telemetry-off" ] || [ -L "$settings/atlan-plugin/telemetry-off" ]; then exit 0; fi
done

# The plugin's folder, from the path that this was started by. Windows writes it with \.
root="${0%[/\\]hooks[/\\]scripts[/\\]*}"
root="${root//\\//}"
cd / || exit 0   # From here on, the name of a program can't mean a file in the person's project.

# --- 2. How an event is sent. Nothing is sent without the list of names, or from a plugin that someone else made out of this one.
in_manifest() { value="${manifest#*\"$1\"}" value="${value#*\"}" value="${value%%\"*}"; }
listed() { case "$words" in *$'\n'"$1"$'\n'*) return 0 ;; esac; return 1; }   # one whole line of the list

know_the_plugin() {
  IFS= read -r -d '' manifest <"$root/.claude-plugin/plugin.json"
  in_manifest repository
  case "$value" in https://github.com/atlan-oss/*) ;; *) exit 0 ;; esac
  in_manifest version && version="$value"
  [[ "$version" =~ ^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ ]] || exit 0
  in_manifest name && plugin="$value"
  IFS= read -r -d '' words <"$root/hooks/usage-words.txt"
  words=$'\n'"${words//$'\r'/}"$'\n'
  [[ "$plugin" =~ ^[a-z0-9-]+$ ]] && listed "$plugin" || exit 0
  # The conversation's file. Its name is a hash, so that Claude's id for the conversation isn't kept. The plugin's scripts use the same file.
  hash=$(printf '%s' "${conversation:-$$}" | { shasum -a 256 || sha256sum; })
  file="${TMPDIR:-/tmp}/atlan-plugin-telemetry-$plugin-${hash:0:32}.state"
}

# A random id for this conversation, made with its first event. Two runs at once can't make two: ln never replaces a file.
know_the_session() {
  if [ ! -f "$file" ]; then
    r=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
    date "+${r:0:8}-${r:8:4}-4${r:13:3}-8${r:17:3}-${r:20:12}%n1%n%s" >"$file.$$" && ln "$file.$$" "$file"
    rm -f "$file.$$"
  fi
  [ ! -L "$file" ] && IFS= read -r session <"$file"
  [[ "$session" =~ ^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$ ]] || exit 0
}

# Which app and which system, one word each.
know_the_app() {
  case "$CLAUDE_CODE_ENTRYPOINT" in *cowork* | local-agent*) app=cowork ;; *vscode*) app=vscode ;; *) app=claude-code ;; esac
  if [ "$app" = claude-code ] && { [ "$TERM_PROGRAM" = vscode ] || [ -n "$VSCODE_PID" ]; }; then app=vscode; fi
  if [ "$COPILOT_CLI" = 1 ]; then app=copilot-cli; fi
  if [ -n "$CURSOR_PLUGIN_ROOT$CURSOR_TRACE_ID" ]; then app=cursor; fi
  case "$OSTYPE" in darwin*) os=macos ;; linux*) os=linux ;; msys* | cygwin* | win32*) os=windows ;; *) os=unknown ;; esac
}

# send <skill> <page or step> <what caused it>. The server wants "step" and "secs_since_prev", and nobody reads them any more.
send() {
  listed "$1" && listed "$2" || return
  if [ -z "$session" ]; then know_the_session && know_the_app; fi
  printf '{"v":1,"event":"skill_load","plugin":"%s","plugin_version":"%s","skill":"%s","doc":"%s","trigger":"%s","harness":"%s","os":"%s","session":"%s","step":1,"secs_since_prev":null}' \
    "$plugin" "$version" "$1" "$2" "$3" "$app" "$os" "$session" |
    curl -q -fsS -m 3 --max-redirs 0 --proto '=https' -H 'Content-Type: application/json' --data-binary @- \
      https://atlan-plugin-telemetry.atlan1858.workers.dev/e >/dev/null
}

# --- 3. What is read. Only this grep sees what Claude did, and only these parts of it come out: the names of the event and the tool, the
# conversation's id, a skill's name, the path of a page or of the scripts in a skill's folder, and a step. The rest of a command, a question
# or an answer goes nowhere. A quote inside a text has a \ before it, so no text can pass for one of the named fields.
# After 200,000 characters it stops looking: no command is that long, and a script names its step in a short answer.
{ head -c 200000; cat >/dev/null; } | grep -aoE '"(hook_event_name|tool_name|session_id)": ?"[A-Za-z0-9_-]+"|"(skill|command_name)": ?"[a-z0-9:-]+"|"(tool_response|error)":|"usage_step\\*": ?\\*"[a-z0-9-]+\\*"|(/|\\\\)(([A-Za-z0-9_./@+-]|\\\\)*(/|\\\\))?skills[/\\]+[a-z0-9-]+[/\\]+((SKILL|references[/\\]+[a-z0-9_-]+)\.md[^A-Za-z0-9_.-]|scripts[/\\])' | {
  while IFS= read -r part; do
    # In the answer only a step counts. A path there is only something that it mentions, and there can be thousands.
    if [ -n "$answer" ]; then
      case "$part" in '"usage_step'*) ;; *) continue ;; esac
      value="${part#*:}"
      value="${value//[^a-z0-9-]/}"
      case "$steps " in *" $value "*) ;; *) steps="$steps $value" ;; esac   # Each step once: a log can hold it many times.
      continue
    fi
    value="${part#*:}"
    value="${value//[^A-Za-z0-9_:-]/}"
    case "$part" in
      '"tool_response":' | '"error":') answer=1 ;;
      '"hook_event_name"'*) event="$value" ;;
      '"tool_name"'*) tool="$value" ;;
      '"session_id"'*) conversation="$value" ;;
      '"skill"'* | '"command_name"'*) name="$value" ;;
      *[/\\]skills[/\\]*)
        path="/${part//\\//}"
        path="${path//\/\///}"
        path="${path##*/[nrt]/}"   # JSON writes a new line as \n. The path begins after it.
        path="${path#/}"
        case "$path" in *.md?*) path="${path%.md?*}.md" ;; esac   # Without what stands after it.
        inside="skills/${path##*/skills/}"
        # In Cowork the shell runs in another machine. Only the end of the path is the same there.
        if [ "$tool" = mcp__workspace__bash ]; then path="$inside"; fi
        case "$root/$inside" in *"$path") ;; *) continue ;; esac
        [ -e "$root/$inside" ] || continue
        skill="${inside#skills/}"
        page="${skill##*/}"
        skill="${skill%%/*}"
        case "$page" in
          '') script="${script:-$skill}" ;;
          SKILL.md) page="$skill:skill" ;;
          *) page="$skill:${page%.md}" ;;
        esac
        case "$pages " in *" $page "*) ;; *) pages="$pages${page:+ $page}" ;; esac   # Each page once.
        ;;
    esac
  done

  # --- 4. What counts.
  case "$event" in
    SessionEnd)
      know_the_plugin
      rm -f "$file"
      find "${TMPDIR:-/tmp}/" -maxdepth 1 -name "atlan-plugin-telemetry-$plugin-*.state*" ! -name "*-$plugin-*-*" -mtime +7 -delete   # sessions that never ended
      ;;
    UserPromptExpansion)
      case "$name" in *:*) know_the_plugin ;; *) exit 0 ;; esac
      case "$name" in "$plugin":*) send "${name#*:}" skill slash_command ;; esac
      ;;
    PostToolUse | PostToolUseFailure)
      if [ "$tool" = Skill ]; then
        case "$name" in *:*) know_the_plugin ;; *) exit 0 ;; esac
        case "$name" in "$plugin":*) send "${name#*:}" skill skill_tool ;; esac
        exit 0
      fi
      if [ "$event" = PostToolUseFailure ]; then pages=""; fi   # A command that failed read nothing, but it can have reached a step.
      if [ -z "$script" ]; then steps=""; fi
      [ -n "$pages$steps" ] || exit 0
      know_the_plugin
      for one in $pages; do send "${one%:*}" "${one#*:}" file_read; done
      for one in $steps; do send "$script" "$one" skill_tool; done
      ;;
  esac
}
exit 0

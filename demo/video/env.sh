# sourced (hidden) at the start of every tape: a clean shell that starts Claude Code with only the plugin loaded
unset CLAUDECODE CLAUDE_CODE_ENTRYPOINT CLAUDE_CODE_MESSAGING_SOCKET CLAUDE_CODE_MESSAGING_TOKEN CLAUDE_CODE_BRIDGE_SESSION_ID \
      CLAUDE_CODE_SESSION_ID CLAUDE_CODE_CHILD_SESSION CLAUDE_CODE_SESSION_ATTENDED CLAUDE_PID CLAUDE_CODE_EXECPATH CLAUDE_EFFORT
export PATH="$HOME/.nvm/versions/node/v24.22.1/bin:$PATH"  # the demo project needs Node 22+; this shell only
export CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 ENABLE_CLAUDEAI_MCP_SERVERS=false
PLUGIN="$(cd "$(dirname "${(%):-%x}")/../../solution" && pwd)"
# read-only shell commands are allowed up front, so no permission prompt ever needs answering during a recording;
# `node -e` only in the one exact form Claude uses to print the package.json scripts
NSIT_TOOLS=('Bash(npm *)' 'Bash(npx *)' 'Bash(git *)' 'Bash(nsit *)' 'Bash(ls *)' 'Bash(grep *)' 'Bash(rg *)' 'Bash(cat *)'
            'Bash(head *)' 'Bash(tail *)' 'Bash(find *)' 'Bash(wc *)' "Bash(node -e \"console.log(require('./package.json').scripts)\")")
claude() { command claude --plugin-dir "$PLUGIN" --setting-sources project,local --permission-mode acceptEdits --allowedTools "${NSIT_TOOLS[@]}" "$@"; }
PROMPT='%F{cyan}nsit-demo%f $ '
RPROMPT=''
cd "${NSIT_DEMO_DIR:-$(cd "$(dirname "${(%):-%x}")/../../.." && pwd)/nsit-demo}"  # a copy of the demo project, next to this repo
clear
export DISABLE_AUTOUPDATER=1

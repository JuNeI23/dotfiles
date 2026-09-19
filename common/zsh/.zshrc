fpath=(/usr/share/zsh/site-functions $fpath)
autoload -Uz compinit colors
compinit

setopt PROMPT_SUBST

HISTFILE=~/.histfile
HISTSIZE=1000
SAVEHIST=1000
bindkey -e

#aliases
zstyle :compinstall filename '/home/duke-junei/.zshrc'
# `exa` n'est plus qu'un lien de compatibilité fourni par le paquet eza :
# on vise directement eza, qui est le projet réellement maintenu.
alias ls='eza -l'
alias nv='nvim'
alias sdnow='shutdown now'
alias nn='nano'


#colors
(cat ~/.cache/wal/sequences &)
source ~/.cache/wal/colors.sh



git_prompt() {
  local branch
  branch=$(git symbolic-ref --short HEAD 2>/dev/null) || return
  echo " ${branch}${reset}"
}

exit_status() {
  [[ $? -ne 0 ]] && echo " ${DANGER}x${RESET}"
}

export PATH="$HOME/.local/bin:$PATH"

#Forcer le bon theme QT
export QT_QPA_PLATFORMTHEME=qt6ct
export QT_SYLE_OVERRIDE=qt6ct

#Config de Hyprshot
export HYPRSHOT_DIR=~/Documents/Photos/Screenshots

# Support PyWal
(cat ~/.cache/wal/sequences &)

PS1="%F{$color14}%~ >%f "
#PS1='${JAUNE}%m${JAUNE}@${JAUNE}%n ${ORANGE}%~ ${JAUNE}: ${SABLE}'

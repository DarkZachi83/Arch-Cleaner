# Arch Cleaner: raz dziennie pokazuje gotowe powiadomienie w pierwszej konsoli.
# Tylko czyta plik z dysku (bez sieci i podprocesow), wiec nie opoznia startu.
if [[ -o interactive && -t 1 ]]; then
  () {
    emulate -L zsh
    zmodload zsh/datetime 2>/dev/null || return 0
    local dir="${XDG_CACHE_HOME:-$HOME/.cache}/arch-cleaner" today= shown= text=
    [[ -s $dir/notice ]] || return 0
    strftime -s today '%Y-%m-%d' $EPOCHSECONDS
    [[ -r $dir/shown ]] && shown="$(<$dir/shown)"
    [[ $shown == $today ]] && return 0
    text="$(<$dir/notice)"
    print -r -- $'\e[1;34mArch:\e[0m '"$text"
    print -r -- "$today" 2>/dev/null >| $dir/shown
    return 0
  }
fi

# Arch Cleaner: raz dziennie pokazuje gotowe powiadomienie w pierwszej konsoli.
if status is-interactive; and isatty stdout
    set -l dir $HOME/.cache/arch-cleaner
    set -q XDG_CACHE_HOME; and test -n "$XDG_CACHE_HOME"; and set dir $XDG_CACHE_HOME/arch-cleaner
    if test -s $dir/notice
        set -l today (date +%F)
        set -l shown ''
        test -r $dir/shown; and read shown <$dir/shown
        if test "$shown" != "$today"
            set_color --bold blue; printf 'Arch: '; set_color normal
            cat $dir/notice; echo
            echo $today >$dir/shown 2>/dev/null
        end
    end
end

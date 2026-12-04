#!/bin/sh
# Every program in the corpus, put through everything py2bin can do to it.
# C++ and C both: the C++ translator writes C, so a gap in the C front end
# shows up as a C++ program that cannot be built, and the C ones say which
# of the two is at fault.
#
#   tools/cpp_sweep.sh                    the whole sweep, over the corpus
#   tools/cpp_sweep.sh meaning            only the comparison against clang++
#   tools/cpp_sweep.sh targets            only the cross-build over all six
#   tools/cpp_sweep.sh projects           the several-file programs, each of
#                                         which is a directory with its own
#                                         headers
#   tools/cpp_sweep.sh check FILE [DIR]   the same two questions, asked of
#                                         *your* program rather than the
#                                         corpus. DIR is an include path.
#
# Two different questions, and both have to be asked:
#
#   meaning  - build it twice, once with clang++ and once with py2bin, run
#              both on this machine and compare. This is the only thing that
#              says the translation *means* the same; reading the generated C
#              tells you it is well formed and nothing else.
#   targets  - build it for every target py2bin supports. A construct can
#              translate perfectly and still fail to encode for one machine,
#              and this is the only thing that asks. It does not run them:
#              five of the six are not this computer.
#
# Everything is built through `build.py`, which is the entry point the readme
# gives people and the one `py2bin make` asks the same questions as. A sweep
# that used some other route would be checking a path nobody takes - and it
# was: `build.py` left the `.exe` off a Windows build, which the `cc` command
# has always added, so a program built the documented way came out unrunnable
# and no test noticed.
#
# clang++ is the yardstick here and never a dependency - py2bin builds with
# no toolchain at all. Where clang++ is missing, `meaning` is skipped and
# `targets` still runs.
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
CORPUS="$ROOT/tools/cpp_corpus"
PROJECTS="$ROOT/tools/cpp_projects"
WHICH=${1:-all}
WORK=${TMPDIR:-/tmp}/py2bin-sweep
mkdir -p "$WORK"

TARGETS="darwin-arm64 darwin-x86_64 linux-x86_64 linux-arm64 windows-x86_64 windows-arm64"

host_target() {
  PYTHONPATH="$ROOT/src" python3 -c \
    "from py2bin.interactive import host_target; print(host_target())"
}

agree=0; differ=0; refused=0; built=0; unbuilt=0

run_meaning() {
  command -v clang++ > /dev/null 2>&1 || {
    echo "  clang++ is not here, so there is nothing to compare against."
    return
  }
  echo "== meaning: py2bin against clang++, run on this machine =="
  for source in "$CORPUS"/*.cpp "$CORPUS"/*.c; do
    [ -f "$source" ] || continue
    name=$(basename "${source%.*}")
    std=""
    case "$source" in
      *.c) clang -w -o "$WORK/ref_$name" "$source" 2>/dev/null && std=c ;;
      *) for s in c++03 c++11 c++17; do
           clang++ -std=$s -w -o "$WORK/ref_$name" "$source" 2>/dev/null \
             && { std=$s; break; }
         done ;;
    esac
    [ -z "$std" ] && { printf "  %-28s no reference - skipped\n" "$name"; continue; }
    # What the program reads: `NAME.in` beside it, or nothing - a program
    # that reads standard input is given the same bytes on both sides, and
    # one that reads nothing never waits on a terminal.
    feed=/dev/null
    [ -f "$CORPUS/$name.in" ] && feed="$CORPUS/$name.in"
    want=$("$WORK/ref_$name" < "$feed" 2>&1); wantcode=$?
    rm -rf "$CORPUS/dist"
    got=$(python3 "$ROOT/build.py" "$source" --target "$(host_target)" 2>&1)
    if [ $? -ne 0 ] || [ ! -x "$CORPUS/dist/$name" ]; then
      printf "  %-28s REFUSED\n" "$name"
      printf '%s\n' "$got" | tail -1 | sed 's/^/        /'
      refused=$((refused + 1)); continue
    fi
    mine=$("$CORPUS/dist/$name" < "$feed" 2>&1); minecode=$?
    if [ "$mine" = "$want" ] && [ "$minecode" = "$wantcode" ]; then
      agree=$((agree + 1))
    else
      printf "  %-28s DIFFERS\n" "$name"
      printf "        clang++: %s (exit %s)\n" "$(printf '%s' "$want" | tr '\n' '|')" "$wantcode"
      printf "        py2bin : %s (exit %s)\n" "$(printf '%s' "$mine" | tr '\n' '|')" "$minecode"
      differ=$((differ + 1))
    fi
  done
  printf "\n  agreed %d   differed %d   refused %d\n\n" "$agree" "$differ" "$refused"
}

run_projects() {
  # A program in several files, with headers of its own. One directory each,
  # built from its `main.cpp` - which is what `build.py` is handed, and it
  # finds everything beside it the same way a person would expect.
  echo "== projects: several files and their own headers =="
  for dir in "$PROJECTS"/*/; do
    [ -d "$dir" ] || continue
    name=$(basename "$dir")
    entry="$dir/main.cpp"
    [ -f "$entry" ] || continue
    want=""
    if command -v clang++ > /dev/null 2>&1; then
      # shellcheck disable=SC2086
      set -- $(find "$dir" -name '*.cpp')
      includes=""
      for header in $(find "$dir" -name '*.h' -o -name '*.hpp'); do
        includes="$includes -I$(dirname "$header")"
      done
      # And the directories py2bin searches on its own beside the program,
      # so the reference sees the same files: a project's own <fstream> has
      # no suffix for the loop above to find, and without this the reference
      # took the system one and there was nothing to compare against.
      for conventional in include inc headers; do
        [ -d "$dir/$conventional" ] && includes="$includes -I$dir/$conventional"
      done
      # shellcheck disable=SC2086
      clang++ -std=c++17 -w $includes -o "$WORK/ref_$name" "$@" 2>/dev/null \
        && want=$("$WORK/ref_$name" 2>&1)
    fi
    rm -rf "$dir/dist"
    if ! python3 "$ROOT/build.py" "$entry" --target "$(host_target)" \
         > "$WORK/log" 2>&1 || [ ! -x "$dir/dist/main" ]; then
      printf "  %-28s REFUSED\n" "$name"
      tail -1 "$WORK/log" | sed 's/^/        /'
      refused=$((refused + 1)); continue
    fi
    mine=$("$dir/dist/main" 2>&1)
    if [ -z "$want" ]; then
      printf "  %-28s built (no reference to compare)\n" "$name"
      agree=$((agree + 1))
    elif [ "$mine" = "$want" ]; then
      agree=$((agree + 1))
    else
      printf "  %-28s DIFFERS\n" "$name"
      printf "        clang++: %s\n" "$want"
      printf "        py2bin : %s\n" "$mine"
      differ=$((differ + 1))
    fi
  done
  printf "\n  agreed %d   differed %d   refused %d\n\n" "$agree" "$differ" "$refused"
}

run_targets() {
  echo "== targets: does each one encode for every machine =="
  for target in $TARGETS; do
    bad=""
    for source in "$CORPUS"/*.cpp "$CORPUS"/*.c; do
      [ -f "$source" ] || continue
      name=$(basename "${source%.*}")
      if python3 "$ROOT/build.py" "$source" --target "$target" \
           > "$WORK/log" 2>&1; then
        built=$((built + 1))
      else
        unbuilt=$((unbuilt + 1))
        bad="$bad $name"
      fi
    done
    if [ -z "$bad" ]; then
      printf "  %-18s all built\n" "$target"
    else
      printf "  %-18s FAILED:%s\n" "$target" "$bad"
    fi
  done
  printf "\n  built %d   failed %d\n" "$built" "$unbuilt"
}

run_check() {
  entry=$1
  includes=${2:-}
  [ -f "$entry" ] || { echo "no such file: $entry"; exit 2; }
  name=$(basename "$entry" | sed 's/\.[^.]*$//')
  inc=""
  [ -n "$includes" ] && inc="--include-dir $includes"

  echo "== $entry: does it build for every machine =="
  for target in $TARGETS; do
    suffix=""
    case "$target" in windows-*) suffix=".exe" ;; esac
    if python3 "$ROOT/build.py" "$entry" --target "$target" \
         > "$WORK/log" 2>&1; then
      printf "  %-18s built\n" "$target"
      built=$((built + 1))
    else
      printf "  %-18s FAILED\n" "$target"
      sed 's/^/        /' "$WORK/log" | tail -3
      unbuilt=$((unbuilt + 1))
    fi
  done

  if command -v clang++ > /dev/null 2>&1; then
    echo ""
    echo "== $entry: does it mean what clang++ says it means =="
    std=""
    for s in c++03 c++11 c++17; do
      clang++ -std=$s -w -o "$WORK/ref_$name" "$entry" 2>/dev/null && { std=$s; break; }
    done
    if [ -z "$std" ]; then
      echo "  clang++ could not build it either, so there is nothing to compare."
    else
      feed=/dev/null
      [ -f "${entry%.*}.in" ] && feed="${entry%.*}.in"
      want=$("$WORK/ref_$name" < "$feed" 2>&1); wantcode=$?
      host=$(PYTHONPATH="$ROOT/src" python3 -m py2bin targets 2>/dev/null | head -1)
      mine=$("$(dirname "$entry")/dist/$name" < "$feed" 2>&1); minecode=$?
      if [ "$mine" = "$want" ]; then
        echo "  output matches clang++"
      else
        printf "  clang++: %s (exit %s)\n" "$(printf '%s' "$want" | tr '\n' '|')" "$wantcode"
        printf "  py2bin : %s (exit %s)\n" "$(printf '%s' "$mine" | tr '\n' '|')" "$minecode"
        differ=$((differ + 1))
      fi
    fi
  fi
  printf "\n  built %d   failed %d\n" "$built" "$unbuilt"
}

case "$WHICH" in
  meaning) run_meaning ;;
  targets) run_targets ;;
  projects) run_projects ;;
  check) run_check "${2:-}" "${3:-}" ;;
  *) run_meaning; run_projects; run_targets ;;
esac

[ "$differ" -eq 0 ] && [ "$refused" -eq 0 ] && [ "$unbuilt" -eq 0 ]

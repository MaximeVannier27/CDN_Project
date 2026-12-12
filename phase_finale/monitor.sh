term=$(basename "$(readlink -f "$(command -v x-terminal-emulator)")")
mode="--window"

while read -r name id; do
  case "$term" in
    gnome-terminal*)
      gnome-terminal "$mode" --title="$name" -- docker exec -it "$id" /bin/sh
      ;;
    xfce4-terminal*)
      xfce4-terminal "$mode" --title="$name" -e "docker exec -it $id /bin/sh" &
      ;;
    mate-terminal*)
      mate-terminal "$mode" --title="$name" -e "docker exec -it $id /bin/sh"
      ;;
    konsole*)
      konsole --new-tab -p tabtitle="$name" -e docker exec -it "$id" /bin/sh &
      ;;
    *)
      echo "Terminal non reconnu ($term) — utilisez tmux : sudo apt install -y tmux"
      break
      ;;
  esac
  mode="--tab"
  sleep 0.2
done < <(docker ps -q | xargs -r docker inspect --format '{{.Config.Hostname}} {{.Id}}' | sort)
#!/bin/bash
DIR="/home/team/lotteh"
# Script setup
while read p; do
  sudo cp $DIR/scripts/$p /usr/local/bin/$p
  sudo chmod a+x /usr/local/bin/$p
done < $DIR/config/ascripts
sudo chmod a-x /usr/local/bin/setup

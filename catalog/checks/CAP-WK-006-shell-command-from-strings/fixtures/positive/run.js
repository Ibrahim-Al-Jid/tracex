const { exec } = require('child_process');

function listDir(dir) {
  return exec(`ls ${dir}`);
}

module.exports = listDir;

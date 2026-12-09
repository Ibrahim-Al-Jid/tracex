const { execFile } = require('child_process');

function listDir(dir) {
  return execFile('ls', [dir]);
}

module.exports = listDir;

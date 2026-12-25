const fs = require('node:fs');

const completed = {};
module.exports = function checkpoint(id, evidence) {
  if (!process.env.FRONTCRAFT_CHECKPOINTS) return;
  completed[id] = evidence;
  fs.writeFileSync(process.env.FRONTCRAFT_CHECKPOINTS, JSON.stringify(completed, null, 2) + '\n');
};

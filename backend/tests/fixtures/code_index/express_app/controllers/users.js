exports.list = function list(req, res) {
  res.json([]);
};
exports.create = (req, res) => res.status(201).json({});
exports.helper = helper;
function helper() {}

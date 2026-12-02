const { Router } = require('express');
const { list, create } = require('../controllers/users');
const router = Router();

router.get('/', list);
router.post('/', create);
router.delete('/:id', async (req, res) => {
  res.status(204).end();
});

module.exports = router;

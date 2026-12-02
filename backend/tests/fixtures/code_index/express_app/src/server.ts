import express, { Request, Response } from 'express';
import { requireAuth } from '../controllers/auth';
import * as util from './util';
import '@/alias/thing';

export interface Options { port: number }
export type Handler = (req: Request, res: Response) => void;

export const router = express.Router();
router.get('/ts', requireAuth, (req: Request, res: Response): void => {
  res.send(util.version);
});

export default function main(opts: Options) {
  const lazy = import('./lazy');
  return lazy;
}

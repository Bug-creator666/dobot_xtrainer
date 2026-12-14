import test from 'node:test';
import assert from 'node:assert/strict';
import { TrainingTimeEstimator, formatDuration, latestStepSeconds } from '../src/trainingTime.js';

const job = (step = 200, state = 'running', extra = {}) => ({
  id: 'job', started: 100, state, telemetry: { step }, config: { params: { log: 200 } }, ...extra,
});

test('duration uses hours, minutes and seconds without wrapping after one day', () => {
  assert.equal(formatDuration(7384), '02:03:04');
  assert.equal(formatDuration(90061), '25:01:01');
  assert.equal(formatDuration(-1), '00:00:00');
  assert.equal(formatDuration(NaN), '—');
});

test('reads actual full-step timing and matches the current progress log', () => {
  const logs = [{ kind: 'training', text: 'step:1K data_s:0.003 updt_s:0.140 step_s:0.144 loss:1.51' }];
  assert.equal(latestStepSeconds(logs, job(1000)), .144);
  assert.equal(latestStepSeconds(logs, job(1200)), null);
  logs.push({ kind: 'training', text: 'step:1K loss:2.0' });
  assert.equal(latestStepSeconds(logs, job(1000)), null);
});

test('uses remaining steps instead of multiplying initialization time; stable between logs', () => {
  const estimator = new TrainingTimeEstimator();
  const initial = estimator.update(job(), 1000, 160, .1);
  assert.equal(initial.elapsedSeconds, 60);
  assert.equal(initial.totalSeconds, 140);
  assert.equal(estimator.update(job(), 1000, 165, .1).totalSeconds, 140);
  assert.equal(estimator.update(job(400), 1000, 180, .1).totalSeconds, 140);
  const resumed = new TrainingTimeEstimator().update(job(5000), 30000, 200, .2);
  assert.equal(resumed.totalSeconds, 5100);
});

test('older logs without step_s are estimated from real progress intervals', () => {
  const estimator = new TrainingTimeEstimator();
  assert.equal(estimator.update(job(), 1000, 160).reason, '估算中');
  assert.equal(estimator.update(job(400), 1000, 180).totalSeconds, 140);
});

test('pauses do not contaminate measured training speed', () => {
  const estimator = new TrainingTimeEstimator();
  estimator.update(job(), 1000, 160);
  estimator.update(job(400), 1000, 180);
  assert.equal(estimator.update(job(400, 'paused'), 1000, 200).reason, '已暂停');
  assert.equal(estimator.update(job(400), 1000, 230).reason, '估算中');
  assert.equal(estimator.update(job(600), 1000, 250).totalSeconds, 190);
});

test('finishing, failed and cancelled jobs never show a false completion estimate', () => {
  const estimator = new TrainingTimeEstimator();
  assert.equal(estimator.update(job(1000), 1000, 200, .1).reason, '收尾中');
  const done = estimator.update(job(1000, 'done', { ended: 270 }), 1000, 900);
  assert.equal(done.elapsedSeconds, 170);
  assert.equal(done.totalSeconds, 170);
  const stopped = estimator.update(job(400, 'cancelled', { ended: 220 }), 1000, 900);
  assert.equal(stopped.elapsedSeconds, 120);
  assert.equal(stopped.totalSeconds, null);
  assert.equal(estimator.update(job(400, 'failed', { ended: 220 }), 1000, 900).totalSeconds, null);
});

test('stale progress and a new task do not reuse a misleading forecast', () => {
  const estimator = new TrainingTimeEstimator();
  estimator.update(job(), 1000, 160, .1);
  assert.equal(estimator.update(job(), 1000, 500, .1).reason, '重新估算中');
  assert.equal(estimator.update(job(100, 'running', { id: 'new-job' }), 1000, 501).reason, '估算中');
});

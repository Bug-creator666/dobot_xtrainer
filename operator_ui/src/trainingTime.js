export function formatDuration(seconds) {
  if (!Number.isFinite(seconds)) return '—';
  const value = Math.max(0, Math.floor(seconds));
  return [Math.floor(value / 3600), Math.floor(value / 60) % 60, value % 60]
    .map(number => String(number).padStart(2, '0')).join(':');
}

export function latestStepSeconds(logs, task) {
  const step = Number(task.telemetry?.step || 0);
  if (step <= 0) return null;
  for (let index = (logs?.length || 0) - 1; index >= 0; index--) {
    const entry = logs[index];
    if (entry.kind !== 'training') continue;
    const text = String(entry.text || '');
    const match = text.match(/\bstep[:=]\s*([\d,.]+)\s*([KM]?)/i);
    if (!match) continue;
    const loggedStep = Number(match[1].replaceAll(',', '')) * ({ K: 1000, M: 1000000 }[match[2].toUpperCase()] || 1);
    if (loggedStep !== step) continue;
    const duration = text.match(/\bstep_s[:=]\s*([\d.eE+-]+)/);
    const seconds = duration ? Number(duration[1]) : NaN;
    return Number.isFinite(seconds) && seconds > 0 ? seconds : null;
  }
  return null;
}

export class TrainingTimeEstimator {
  constructor() {
    this.id = null;
    this.state = null;
    this.samples = [];
  }

  update(task, targetSteps, now, loggedStepSeconds = null) {
    const started = Number(task.started);
    const end = task.ended == null ? now : Number(task.ended);
    const elapsedSeconds = task.started == null ? 0 : Math.max(0, end - started);
    const result = (totalSeconds, reason, explanation) => ({ elapsedSeconds, totalSeconds, reason, explanation });
    const id = task.id ?? task.started;
    const step = Math.max(0, Number(task.telemetry?.step || 0));
    const last = this.samples.at(-1);
    if (id !== this.id || (task.state === 'running' && this.state !== 'running') ||
        (last && (step < last.step || now < last.time))) this.samples = [];
    this.id = id;
    this.state = task.state;

    if (task.started == null) return result(null, '—', '尚未启动训练');
    if (task.state === 'done') return result(elapsedSeconds, null, '训练完成，右侧为实际总时长');
    if (task.state === 'paused') return result(null, '已暂停', '继续训练后重新估算总时长');
    if (task.state === 'stopping') return result(null, '停止中', '正在结束训练');
    if (['failed', 'cancelled'].includes(task.state)) return result(null, '—', '任务已结束，不再估算完成时间');
    if (task.state !== 'running' || step <= 0 || !Number.isFinite(targetSteps) || targetSteps <= 0)
      return result(null, '估算中', '等待实际训练步速');
    if (step >= targetSteps) return result(null, '收尾中', '训练步数已完成，等待最终保存和退出');

    if (!this.samples.length || step > this.samples.at(-1).step) {
      this.samples.push({ step, time: now });
      this.samples = this.samples.slice(-12);
    }
    const first = this.samples[0], anchor = this.samples.at(-1);
    const sampledSeconds = anchor.step > first.step ? (anchor.time-first.time)/(anchor.step-first.step) : null;
    const secondsPerStep = Number.isFinite(loggedStepSeconds) && loggedStepSeconds > 0 ? loggedStepSeconds : sampledSeconds;
    if (!(secondsPerStep > 0)) return result(null, '估算中', '等待连续训练进度，尚无可靠步速');
    const logInterval = Number(task.config?.params?.log) || (anchor.step-first.step)/(this.samples.length-1) || 1;
    const finish = anchor.time + (targetSteps-anchor.step)*secondsPerStep;
    if (now-anchor.time > Math.max(60, 3*logInterval*secondsPerStep) || now > finish+5)
      return result(null, '重新估算中', '训练日志暂未更新，等待最新步速');
    return result(Math.max(elapsedSeconds, finish-started), null, '时:分:秒；按实际训练步速动态估算，包含已耗时，实际时长可能变化');
  }
}

import type { TimeOfDayPhase } from '../types';

/**
 * Lightweight, zero-asset Web Audio ambient soundscape for the 3D Village.
 * Muted by default; AudioContext is created lazily only when the user opts in.
 * - Dawn/Day: gentle bird chirps
 * - Dusk/Night: soft cricket trills
 * - Top of hour (and brief welcome chime on enable): warm Clocktower bell chord
 */
export class VillageAudio {
  private ctx: AudioContext | null = null;
  private enabled = false;
  private phase: TimeOfDayPhase = 'day';
  private timer: ReturnType<typeof setInterval> | null = null;
  private lastChimeHour = new Date().getHours();

  get isEnabled(): boolean {
    return this.enabled;
  }

  playMetroWhoosh() {
    if (!this.enabled || !this.ctx || this.ctx.state !== 'running') return;
    const now = this.ctx.currentTime;
    const osc = this.ctx.createOscillator();
    const gain = this.ctx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(110, now);
    osc.frequency.exponentialRampToValueAtTime(185, now + 0.45);
    osc.frequency.exponentialRampToValueAtTime(95, now + 1.1);
    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.linearRampToValueAtTime(0.018, now + 0.35);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + 1.15);
    osc.connect(gain);
    gain.connect(this.ctx.destination);
    osc.onended = () => {
      osc.disconnect();
      gain.disconnect();
    };
    osc.start(now);
    osc.stop(now + 1.2);
  }

  setPhase(phase: TimeOfDayPhase) {
    this.phase = phase;
  }

  setEnabled(next: boolean) {
    if (this.enabled === next) return;
    this.enabled = next;

    if (!next) {
      this.stopLoop();
      if (this.ctx && this.ctx.state === 'running') {
        void this.ctx.suspend().catch(() => {});
      }
      return;
    }

    const AudioCtx =
      typeof window !== 'undefined'
        ? window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
        : undefined;
    if (!AudioCtx) {
      this.enabled = false;
      return;
    }

    if (!this.ctx) {
      try {
        this.ctx = new AudioCtx();
      } catch {
        this.enabled = false;
        return;
      }
    }

    const playWelcome = () => {
      if (this.enabled && this.ctx && this.ctx.state === 'running') {
        this.playBellChime(0.055);
      }
    };
    if (this.ctx.state === 'suspended') {
      void this.ctx.resume().then(playWelcome).catch(() => {});
    } else {
      playWelcome();
    }

    this.startLoop();
  }

  private startLoop() {
    this.stopLoop();
    this.timer = setInterval(() => {
      if (!this.enabled || !this.ctx || this.ctx.state !== 'running' || document.hidden) return;
      const now = new Date();
      if (now.getMinutes() === 0 && now.getHours() !== this.lastChimeHour) {
        this.lastChimeHour = now.getHours();
        this.playBellChime(0.08);
        return;
      }
      if (this.phase === 'day' || this.phase === 'dawn') {
        if (Math.random() < 0.72) this.playBirdChirp();
      } else {
        if (Math.random() < 0.78) this.playCricketTrill();
      }
    }, 3600);
  }

  private stopLoop() {
    if (this.timer !== null) {
      clearInterval(this.timer);
      this.timer = null;
    }
  }

  private playBirdChirp() {
    if (!this.ctx) return;
    const t0 = this.ctx.currentTime;
    const notes = Math.random() < 0.5 ? 2 : 3;
    const baseFreq = 1850 + Math.random() * 650;

    for (let i = 0; i < notes; i++) {
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();
      osc.type = 'sine';
      const start = t0 + i * 0.13;
      osc.frequency.setValueAtTime(baseFreq, start);
      osc.frequency.exponentialRampToValueAtTime(baseFreq * 1.28, start + 0.06);
      osc.frequency.exponentialRampToValueAtTime(baseFreq * 0.96, start + 0.11);

      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.linearRampToValueAtTime(0.028, start + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.115);

      osc.connect(gain);
      gain.connect(this.ctx.destination);
      osc.onended = () => {
        osc.disconnect();
        gain.disconnect();
      };
      osc.start(start);
      osc.stop(start + 0.12);
    }
  }

  private playCricketTrill() {
    if (!this.ctx) return;
    const t0 = this.ctx.currentTime;
    const freq = 4100 + Math.random() * 450;

    for (let i = 0; i < 4; i++) {
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();
      osc.type = 'sine';
      const start = t0 + i * 0.075;
      osc.frequency.setValueAtTime(freq, start);

      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.linearRampToValueAtTime(0.012, start + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.055);

      osc.connect(gain);
      gain.connect(this.ctx.destination);
      osc.onended = () => {
        osc.disconnect();
        gain.disconnect();
      };
      osc.start(start);
      osc.stop(start + 0.06);
    }
  }

  private playBellChime(volume: number) {
    if (!this.ctx) return;
    const t0 = this.ctx.currentTime;
    // Warm harmonic bell overtones (A4 + E5)
    for (const [freq, mult] of [
      [440, 1.0],
      [659.25, 0.45],
      [880, 0.25],
    ]) {
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(freq, t0);

      gain.gain.setValueAtTime(0.0001, t0);
      gain.gain.linearRampToValueAtTime(volume * mult, t0 + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, t0 + 1.45);

      osc.connect(gain);
      gain.connect(this.ctx.destination);
      osc.onended = () => {
        osc.disconnect();
        gain.disconnect();
      };
      osc.start(t0);
      osc.stop(t0 + 1.5);
    }
  }

  /** Soft two-tone dispatch chime when the Fire Station truck rolls out (respects enabled flag). */
  playFireSirenBlip() {
    if (!this.enabled || !this.ctx || this.ctx.state !== 'running') return;
    const t0 = this.ctx.currentTime;
    const osc = this.ctx.createOscillator();
    const gain = this.ctx.createGain();
    osc.type = 'triangle';
    osc.frequency.setValueAtTime(520, t0);
    osc.frequency.linearRampToValueAtTime(740, t0 + 0.22);
    osc.frequency.linearRampToValueAtTime(520, t0 + 0.44);
    gain.gain.setValueAtTime(0.0001, t0);
    gain.gain.linearRampToValueAtTime(0.025, t0 + 0.04);
    gain.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.48);
    osc.connect(gain);
    gain.connect(this.ctx.destination);
    osc.onended = () => {
      osc.disconnect();
      gain.disconnect();
    };
    osc.start(t0);
    osc.stop(t0 + 0.5);
  }

  dispose() {
    this.stopLoop();
    this.enabled = false;
    if (this.ctx) {
      void this.ctx.close().catch(() => {});
      this.ctx = null;
    }
  }
}

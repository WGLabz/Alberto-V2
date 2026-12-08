import type {
  PropMountContext,
  TimeOfDayPhase,
  VillageProp,
  VillageWorldSnapshot,
} from '../types';

export class PropRegistry {
  private props: VillageProp[] = [];
  private ctx: PropMountContext | null = null;

  register(prop: VillageProp) {
    this.props.push(prop);
    if (this.ctx) {
      prop.mount(this.ctx);
    }
  }

  mountAll(ctx: PropMountContext) {
    this.ctx = ctx;
    for (const prop of this.props) {
      prop.mount(ctx);
    }
  }

  notifySnapshot(snapshot: VillageWorldSnapshot) {
    for (const prop of this.props) {
      prop.onSnapshot?.(snapshot);
    }
  }

  notifyEnvironment(phase: TimeOfDayPhase, hour: number) {
    for (const prop of this.props) {
      prop.onEnvironment?.(phase, hour);
    }
  }

  update(dt: number, elapsed: number, snapshot: VillageWorldSnapshot) {
    for (const prop of this.props) {
      prop.update?.(dt, elapsed, snapshot);
    }
  }

  dispose() {
    for (const prop of this.props) {
      prop.dispose();
    }
    this.props = [];
    this.ctx = null;
  }
}

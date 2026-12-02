import { UIAbility } from '@kit.AbilityKit';
import { window } from '@kit.ArkUI';
import { BusinessError } from '@kit.BasicServicesKit';
import { hilog } from '@kit.PerformanceAnalysisKit';

const DOMAIN: number = 0x0001;
const TAG: string = 'StationLink';

export default class EntryAbility extends UIAbility {
  onWindowStageCreate(windowStage: window.WindowStage): void {
    windowStage.loadContent('pages/Index', (err: BusinessError) => {
      if (err && err.code) {
        hilog.error(DOMAIN, TAG, 'loadContent failed: %{public}s', JSON.stringify(err));
        return;
      }
      // 深色状态栏 / 导航栏，与 145 控制台保持一致
      try {
        windowStage.getMainWindowSync().setWindowSystemBarProperties({
          statusBarColor: '#0B111C',
          statusBarContentColor: '#FFFFFF',
          navigationBarColor: '#0B111C',
          navigationBarContentColor: '#FFFFFF'
        });
      } catch (e) {
        hilog.warn(DOMAIN, TAG, 'setWindowSystemBarProperties failed: %{public}s', JSON.stringify(e));
      }
    });
  }
}

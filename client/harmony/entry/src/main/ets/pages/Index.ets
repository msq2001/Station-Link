import { webview } from '@kit.ArkWeb';
import { abilityAccessCtrl, Permissions } from '@kit.AbilityKit';
import { BusinessError } from '@kit.BasicServicesKit';

// 145 控制台地址：可在登录页里改服务器，但首次启动必须能打开这里
const SERVER_URL: string = 'http://192.168.1.145:8010/';

@Entry
@Component
struct Index {
  controller: webview.WebviewController = new webview.WebviewController();
  uiContext: UIContext = this.getUIContext();
  @State loading: boolean = true;
  @State errorText: string = '';

  aboutToAppear(): void {
    // 系统级授权：麦克风（网页侧授权在 Web.onPermissionRequest 中处理）
    const hostContext = this.uiContext.getHostContext();
    if (hostContext) {
      const perms: Array<Permissions> = ['ohos.permission.MICROPHONE'];
      abilityAccessCtrl.createAtManager().requestPermissionsFromUser(hostContext, perms)
        .then((data) => {
          console.info('mic permission authResults: ' + data.authResults.join(','));
        })
        .catch((error: BusinessError) => {
          console.error('request mic permission failed: ' + error.code + ' ' + error.message);
        });
    }
  }

  build() {
    Stack() {
      Web({ src: SERVER_URL, controller: this.controller })
        .javaScriptAccess(true)
        .domStorageAccess(true)
        .databaseAccess(true)
        .fileAccess(false)
        .mixedMode(MixedMode.All)
        .mediaPlayGestureAccess(false)
        .zoomAccess(false)
        .onPageBegin(() => {
          this.loading = true;
        })
        .onPageEnd(() => {
          this.loading = false;
          this.errorText = '';
        })
        .onErrorReceive((event) => {
          if (event && event.request.isMainFrame() && event.error) {
            this.loading = false;
            this.errorText = event.error.getErrorInfo();
          }
        })
        .onPermissionRequest((event) => {
          if (event) {
            // 页面固定来自内网 145，只服务对讲/小智录音，直接授予页面请求的媒体权限
            event.request.grant(event.request.getAccessibleResource());
          }
        })
        .width('100%')
        .height('100%')

      if (this.loading) {
        Column() {
          LoadingProgress()
            .width(40)
            .height(40)
            .color('#3B82F6')
          Text('正在连接台站服务…')
            .fontSize(13)
            .fontColor('#8FA3BF')
            .margin({ top: 12 })
        }
        .width('100%')
        .height('100%')
        .justifyContent(FlexAlign.Center)
        .backgroundColor('#0B111C')
      }

      if (this.errorText !== '') {
        Column() {
          Text('无法连接台站服务')
            .fontSize(17)
            .fontWeight(FontWeight.Medium)
            .fontColor('#E6EEFC')
          Text(SERVER_URL + '\n' + this.errorText)
            .fontSize(12)
            .fontColor('#8FA3BF')
            .textAlign(TextAlign.Center)
            .margin({ top: 10 })
          Button('重新加载')
            .fontSize(14)
            .height(38)
            .margin({ top: 18 })
            .backgroundColor('#2563EB')
            .onClick(() => {
              this.errorText = '';
              this.loading = true;
              this.controller.loadUrl(SERVER_URL);
            })
        }
        .width('100%')
        .height('100%')
        .padding({ left: 24, right: 24 })
        .justifyContent(FlexAlign.Center)
        .backgroundColor('#0B111C')
      }
    }
    .width('100%')
    .height('100%')
    .backgroundColor('#0B111C')
  }
}

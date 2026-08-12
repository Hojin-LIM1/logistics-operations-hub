# Build information

- Build date: 2026-08-10
- Target: Windows, .NET Framework 4.x, Python 3.12
- Hub file version: 0.2.0.0
- Inbound file version: 1.0.5.0

## Rebuild

```powershell
cmd /c launcher-source\build.cmd
cmd /c modules\inbound\source\test.cmd
cmd /c modules\inbound\source\build.cmd
```

입고 실행파일을 재빌드한 뒤 `modules\inbound\source\PMS-EzAdmin_InboundReconcile.exe`를 `modules\inbound\PMS-EzAdmin_입고대조.exe`로 복사한다. `BUILD-MANIFEST.sha256`은 이번 배포 실행파일과 대응 소스의 해시를 기록한다.

현재 작업은 독립 zip 원본을 기반으로 수행되어 Git commit SHA가 없다. 따라서 존재하지 않는 커밋 식별자를 꾸미지 않고 파일 해시를 재현성 증적으로 사용한다.

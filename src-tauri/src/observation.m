// One owner, one latest frame. Picker and lifetime state are main-queue confined.
#import <AppKit/AppKit.h>
#import <AVFoundation/AVFoundation.h>
#import <CoreImage/CoreImage.h>
#import <ScreenCaptureKit/ScreenCaptureKit.h>

API_AVAILABLE(macos(14.0))
@interface TLBObservation : NSObject <SCContentSharingPickerObserver, SCStreamDelegate, SCStreamOutput, AVCaptureVideoDataOutputSampleBufferDelegate>
@property(copy) NSString *session;
@property BOOL display;
@property(weak) NSWindow *workbench;
@property CGRect displayBounds;
@property(atomic) CGRect mask;
@property BOOL picking;
@property(atomic) BOOL stopped;
@property(strong) SCStream *stream;
@property(strong) AVCaptureSession *camera;
@property(strong) dispatch_queue_t frames;
@property(strong) CIContext *context;
@property(strong) NSTimer *watchdog;
@property NSTimeInterval heartbeat;
@property NSTimeInterval lastSample;
@property(copy) NSString *latest;
- (void)close;
@end

static TLBObservation *activeObservation API_AVAILABLE(macos(14.0));

@implementation TLBObservation
- (void)close {
    if (self.stopped) return;
    self.stopped = YES;
    [_watchdog invalidate];
    _watchdog = nil;
    [NSDistributedNotificationCenter.defaultCenter removeObserver:self];
    [NSWorkspace.sharedWorkspace.notificationCenter removeObserver:self];
    [NSNotificationCenter.defaultCenter removeObserver:self];
    if (_picking || _stream) {
        SCContentSharingPicker *picker = SCContentSharingPicker.sharedPicker;
        [picker removeObserver:self];
        picker.active = NO;
        _picking = NO;
    }
    [_stream stopCaptureWithCompletionHandler:nil];
    _stream = nil;
    AVCaptureSession *camera = _camera;
    _camera = nil;
    if (camera) dispatch_async(_frames, ^{ [camera stopRunning]; });
    @synchronized (self) { _latest = nil; }
    if (activeObservation == self) activeObservation = nil;
}

- (void)interrupted:(NSNotification *)notification {
    dispatch_async(dispatch_get_main_queue(), ^{ [self close]; });
}

// The live preview, clock and change list must not trigger a new change on
// every update. Map AppKit points (bottom left) to the selected display, then
// scale to the actual CIImage dimensions. No second screen permission needed.
- (void)updateMask:(NSNotification *)notification {
    CGRect screen = self.displayBounds;
    if (!self.workbench || CGRectIsEmpty(screen)) { [self close]; return; }
    CGFloat bottom = NSMaxY(NSScreen.screens.firstObject.frame) - CGRectGetMaxY(screen);
    NSRect frame = NSInsetRect(self.workbench.frame, -2, -2);
    self.mask = CGRectMake((NSMinX(frame) - CGRectGetMinX(screen)) / screen.size.width,
                           (NSMinY(frame) - bottom) / screen.size.height,
                           frame.size.width / screen.size.width, frame.size.height / screen.size.height);
}

- (void)begin:(NSString *)kind {
    _frames = dispatch_queue_create("com.trilobite.observation.frames", DISPATCH_QUEUE_SERIAL);
    _context = [CIContext contextWithOptions:@{ kCIContextCacheIntermediates: @NO }];
    _heartbeat = NSProcessInfo.processInfo.systemUptime;
    __weak TLBObservation *owner = self;
    _watchdog = [NSTimer scheduledTimerWithTimeInterval:1 repeats:YES block:^(NSTimer *timer) {
        TLBObservation *current = owner;
        if (!current || NSProcessInfo.processInfo.systemUptime - current.heartbeat > 5) {
            [timer invalidate];
            [current close];
        }
    }];
    [NSDistributedNotificationCenter.defaultCenter addObserver:self selector:@selector(interrupted:)
        name:@"com.apple.screenIsLocked" object:nil];
    [NSWorkspace.sharedWorkspace.notificationCenter addObserver:self selector:@selector(interrupted:)
        name:NSWorkspaceWillSleepNotification object:nil];
    if ([kind isEqualToString:@"camera"]) {
        [AVCaptureDevice requestAccessForMediaType:AVMediaTypeVideo completionHandler:^(BOOL allowed) {
            dispatch_async(dispatch_get_main_queue(), ^{
                if (self.stopped) return;
                if (!allowed) { [self close]; return; }
                [self startCamera];
            });
        }];
        return;
    }
    _picking = YES;
    _display = [kind isEqualToString:@"display"];
    SCContentSharingPicker *picker = SCContentSharingPicker.sharedPicker;
    SCContentSharingPickerConfiguration *config = [SCContentSharingPickerConfiguration new];
    config.allowedPickerModes = _display ? SCContentSharingPickerModeSingleDisplay : SCContentSharingPickerModeSingleWindow;
    config.allowsChangingSelectedContent = NO;
    if (!_display && NSBundle.mainBundle.bundleIdentifier)
        config.excludedBundleIDs = @[NSBundle.mainBundle.bundleIdentifier];
    picker.defaultConfiguration = config;
    [picker addObserver:self];
    picker.active = YES;
    [picker presentPickerUsingContentStyle:_display ? SCShareableContentStyleDisplay : SCShareableContentStyleWindow];
}

- (void)startCamera {
    AVCaptureDevice *device = [AVCaptureDevice defaultDeviceWithMediaType:AVMediaTypeVideo];
    AVCaptureDeviceInput *input = device ? [AVCaptureDeviceInput deviceInputWithDevice:device error:NULL] : nil;
    AVCaptureSession *camera = [AVCaptureSession new];
    if (!input || ![camera canAddInput:input]) { [self close]; return; }
    [camera addInput:input];
    if ([camera canSetSessionPreset:AVCaptureSessionPreset1280x720])
        camera.sessionPreset = AVCaptureSessionPreset1280x720;
    AVCaptureVideoDataOutput *output = [AVCaptureVideoDataOutput new];
    output.alwaysDiscardsLateVideoFrames = YES;
    [output setSampleBufferDelegate:self queue:_frames];
    if (![camera canAddOutput:output]) { [self close]; return; }
    [camera addOutput:output];
    _camera = camera;
    for (NSString *notification in @[AVCaptureSessionRuntimeErrorNotification, AVCaptureSessionWasInterruptedNotification, AVCaptureSessionDidStopRunningNotification]) {
        [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(interrupted:) name:notification object:camera];
    }
    dispatch_async(_frames, ^{ [camera startRunning]; });
}

- (void)contentSharingPicker:(SCContentSharingPicker *)picker didCancelForStream:(SCStream *)stream {
    [self interrupted:nil];
}
- (void)contentSharingPickerStartDidFailWithError:(NSError *)error { [self interrupted:nil]; }
- (void)contentSharingPicker:(SCContentSharingPicker *)picker didUpdateWithFilter:(SCContentFilter *)filter forStream:(SCStream *)stream {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (self.stopped) return;
        if (!self.picking || stream || filter.style != (self.display ? SCShareableContentStyleDisplay : SCShareableContentStyleWindow)) {
            [self close];
            return;
        }
        if (self.display) {
            self.displayBounds = filter.contentRect;
            if (@available(macOS 15.2, *)) {
                SCDisplay *selected = filter.includedDisplays.firstObject;
                if (selected) self.displayBounds = selected.frame;
            }
            [self updateMask:nil];
            if (self.stopped) return;
            for (NSString *name in @[NSWindowDidMoveNotification, NSWindowDidResizeNotification]) {
                [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(updateMask:)
                    name:name object:self.workbench];
            }
            [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(interrupted:)
                name:NSApplicationDidChangeScreenParametersNotification object:nil];
        }
        CGSize size = filter.contentRect.size;
        CGFloat longest = MAX(size.width, size.height);
        if (longest < 1) { [self close]; return; }
        CGFloat scale = MIN(1440 / longest, filter.pointPixelScale);
        SCStreamConfiguration *cfg = [SCStreamConfiguration new];
        cfg.width = MAX(2, (NSInteger)(size.width * scale) & ~1);
        cfg.height = MAX(2, (NSInteger)(size.height * scale) & ~1);
        cfg.minimumFrameInterval = CMTimeMake(1, 4);
        cfg.queueDepth = 3;
        cfg.showsCursor = NO;
        cfg.capturesAudio = NO;
        SCStream *capture = [[SCStream alloc] initWithFilter:filter configuration:cfg delegate:self];
        self.stream = capture;
        self.picking = NO;
        if (![capture addStreamOutput:self type:SCStreamOutputTypeScreen sampleHandlerQueue:self.frames error:NULL]) {
            [self close];
            return;
        }
        [capture startCaptureWithCompletionHandler:^(NSError *error) {
            dispatch_async(dispatch_get_main_queue(), ^{
                if (error) [self close];
                else if (self.stopped) [capture stopCaptureWithCompletionHandler:nil];
            });
        }];
    });
}

- (void)stream:(SCStream *)stream didStopWithError:(NSError *)error { [self interrupted:nil]; }

- (void)stream:(SCStream *)stream didOutputSampleBuffer:(CMSampleBufferRef)sample ofType:(SCStreamOutputType)type {
    if (type != SCStreamOutputTypeScreen || !CMSampleBufferIsValid(sample)) return;
    NSArray *items = (__bridge NSArray *)CMSampleBufferGetSampleAttachmentsArray(sample, false);
    NSNumber *status = [items.firstObject objectForKey:SCStreamFrameInfoStatus];
    if (!status || status.integerValue == SCFrameStatusIdle) return;
    if (status.integerValue != SCFrameStatusComplete && status.integerValue != SCFrameStatusStarted) {
        [self interrupted:nil];
        return;
    }
    [self encode:sample];
}

- (void)captureOutput:(AVCaptureOutput *)output didOutputSampleBuffer:(CMSampleBufferRef)sample fromConnection:(AVCaptureConnection *)connection {
    // Throttle the camera before JPEG conversion. The latest sample replaces stale frames.
    if (_lastSample && NSProcessInfo.processInfo.systemUptime - _lastSample < 0.24) return;
    _lastSample = NSProcessInfo.processInfo.systemUptime;
    [self encode:sample];
}

- (void)encode:(CMSampleBufferRef)sample {
    @autoreleasepool {
        CVPixelBufferRef pixels = CMSampleBufferGetImageBuffer(sample);
        if (!pixels) return;
        CIImage *image = [CIImage imageWithCVPixelBuffer:pixels];
        if (self.display) {
            CGRect bounds = image.extent;
            CGRect cover = CGRectApplyAffineTransform(self.mask,
                CGAffineTransformMakeScale(bounds.size.width, bounds.size.height));
            cover = CGRectIntersection(CGRectIntegral(cover), bounds);
            if (!CGRectIsEmpty(cover)) {
                CIImage *mask = [[CIImage imageWithColor:CIColor.blackColor] imageByCroppingToRect:cover];
                image = [mask imageByCompositingOverImage:image];
            }
        }
        CGFloat longest = MAX(image.extent.size.width, image.extent.size.height);
        if (longest > 1440)
            image = [image imageByApplyingTransform:CGAffineTransformMakeScale(1440 / longest, 1440 / longest)];
        CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        NSData *jpeg = [_context JPEGRepresentationOfImage:image colorSpace:space options:@{}];
        CGColorSpaceRelease(space);
        if (!jpeg.length) { [self interrupted:nil]; return; }
        NSString *frame = [NSString stringWithFormat:@"%.0f:%@", NSDate.date.timeIntervalSince1970 * 1000,
                           [jpeg base64EncodedStringWithOptions:0]];
        @synchronized (self) { if (!self.stopped) self.latest = frame; }
    }
}
@end

char *tlb_observation(const char *session, const char *action, uintptr_t owner) {
    if (@available(macOS 14.0, *)) {
        __block char *result = NULL;
        void (^work)(void) = ^{
            @autoreleasepool {
                NSString *key = [NSString stringWithUTF8String:session];
                NSString *op = [NSString stringWithUTF8String:action];
                TLBObservation *current = activeObservation;
                if ([op isEqualToString:@"stop"]) {
                    if (!key.length || [current.session isEqual:key]) [current close];
                } else if ([op isEqualToString:@"poll"]) {
                    if (![current.session isEqual:key]) return;
                    current.heartbeat = NSProcessInfo.processInfo.systemUptime;
                    NSString *payload;
                    @synchronized (current) {
                        payload = current.latest;
                        current.latest = nil;
                    }
                    result = strdup(payload ? payload.UTF8String : "pending");
                } else if (current) {
                    result = strdup("busy");
                } else {
                    TLBObservation *next = [TLBObservation new];
                    next.session = key;
                    if (owner) {
                        for (NSWindow *window in NSApp.windows) {
                            if ((uintptr_t)(__bridge void *)window == owner) next.workbench = window;
                        }
                        if (!next.workbench) return;
                    }
                    activeObservation = next;
                    [next begin:op];
                    result = strdup("pending");
                }
            }
        };
        if (NSThread.isMainThread) work();
        else dispatch_sync(dispatch_get_main_queue(), work);
        return result ?: strdup("ended");
    }
    return strdup("unsupported");
}

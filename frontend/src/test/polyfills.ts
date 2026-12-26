if (typeof window.AnimationEvent === 'undefined') {
    window.AnimationEvent = class AnimationEvent extends Event {
        constructor(type: string, init?: AnimationEventInit) {
            super(type, init)
        }
    } as typeof window.AnimationEvent
}

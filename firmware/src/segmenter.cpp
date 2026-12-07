#include "motioncue.h"
#include <cmath>
#include <stdexcept>
namespace motioncue {
Segmenter::Segmenter(float rate): sample_rate_hz(rate) {
    if(!std::isfinite(rate) || rate<=0 || rate>1000)throw std::invalid_argument("Invalid sample rate");
}
bool Segmenter::push(const Sample& s) {
    if(!std::isfinite(s.t) || (initialized && (s.t<=previous || s.t-previous>2.5f/sample_rate_hz))) {
        *this=Segmenter{sample_rate_hz}; return false;
    }
    for(float x:s.axis) if(!std::isfinite(x)) { *this=Segmenter{sample_rate_hz}; return false; }
    previous=s.t;
    if(!initialized) { for(int a=0;a<3;++a)baseline[a]=s.axis[a];initialized=true; }
    float acc=0,gyro=0,magnitude=0,reference=0;
    for(int a=0;a<3;++a) {
        float d=s.axis[a]-baseline[a];acc+=d*d;gyro+=s.axis[a+3]*s.axis[a+3];
        magnitude+=s.axis[a]*s.axis[a];reference+=baseline[a]*baseline[a];
    }
    bool moving=acc>1.2f*1.2f || gyro>.7f*.7f;
    // Settling ignores final tilt: a handheld controller rarely returns to its exact start angle.
    // During capture, the still reading before onset is also accepted, since vigorous
    // motion can drag the running baseline away from rest.
    magnitude=std::sqrt(magnitude);
    bool near_rest=std::fabs(magnitude-std::sqrt(reference))<.6f ||
                   (state==MotionState::CAPTURING && std::fabs(magnitude-rest)<.6f);
    bool settled=near_rest && gyro<.35f*.35f;
    if(state==MotionState::IDLE) {
        for(int a=0;a<3;++a)baseline[a]+=.02f*(s.axis[a]-baseline[a]);
        pre.push_back(s);
        while(!pre.empty() && (s.t-pre.front().t>.15f || pre.size()>32))pre.erase(pre.begin());
        onset=moving ? (onset<0?s.t:onset) : -1;
        if(onset>=0 && s.t-onset>=.04f) {
            event=pre;started=s.t;quiet=-1;state=MotionState::CAPTURING;
            const auto& a=pre.front().axis;rest=std::sqrt(a[0]*a[0]+a[1]*a[1]+a[2]*a[2]);
        }
    } else if(state==MotionState::CAPTURING) {
        event.push_back(s);quiet=settled?(quiet<0?s.t:quiet):-1;
        bool overlong=s.t-started>=2.f || event.size()>=256;
        if(overlong || (quiet>=0 && s.t-quiet>=.2f)) {
            ended=s.t;quiet=-1;state=MotionState::WAIT_FOR_IDLE;
            return !overlong;
        }
    } else {
        for(int a=0;a<3;++a)baseline[a]+=.02f*(s.axis[a]-baseline[a]);
        quiet=settled?(quiet<0?s.t:quiet):-1;
        if(quiet>=0 && s.t-quiet>=.2f && s.t-ended>=.5f) {
            state=MotionState::IDLE;onset=quiet=-1;pre.clear();
        }
    }
    return false;
}
}

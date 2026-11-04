#include "control_admission.hpp"
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/callable.hpp>
#include <cmath>
#include <algorithm>
namespace godot {
namespace {
Dictionary failure(const char *reason) { Dictionary d; d["ok"]=false; d["error"]=reason; return d; }
bool number(const Variant &v) { return v.get_type()==Variant::FLOAT || v.get_type()==Variant::INT; }
bool finite_number(const Variant &v) { return number(v) && std::isfinite(double(v)); }
bool can_slide(const Dictionary &d) { String e=d.get("error",String()); return e=="static_object_collision" || e=="terrain_step_exceeded"; }
}
void OVMotionIngress::_bind_methods() {
    ClassDB::bind_method(D_METHOD("cursor"),&OVMotionIngress::cursor);
    ClassDB::bind_method(D_METHOD("held_jump"),&OVMotionIngress::held_jump);
    ClassDB::bind_method(D_METHOD("admit","body"),&OVMotionIngress::admit);
    ClassDB::bind_method(D_METHOD("consume","seconds"),&OVMotionIngress::consume);
    ClassDB::bind_method(D_METHOD("get_admitted_sequence"),&OVMotionIngress::get_admitted_sequence);
    ClassDB::bind_method(D_METHOD("get_resolved_sequence"),&OVMotionIngress::get_resolved_sequence);
    ClassDB::bind_method(D_METHOD("get_queued_seconds"),&OVMotionIngress::get_queued_seconds);
    ADD_PROPERTY(PropertyInfo(Variant::INT,"admitted_sequence"),"","get_admitted_sequence");
    ADD_PROPERTY(PropertyInfo(Variant::INT,"resolved_sequence"),"","get_resolved_sequence");
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT,"queued_seconds"),"","get_queued_seconds");
}
Dictionary OVMotionIngress::cursor() const {
    Dictionary d;d["sequence"]=std::max(resolved_sequence,progress_sequence);d["step_index"]=progress_step;d["seconds"]=progress_seconds;d["complete"]=progress_sequence<=resolved_sequence;return d;
}
Dictionary OVMotionIngress::admit(const Dictionary &body) {
    Variant raw=body.get("sequence",Variant());
    if(!number(raw))return failure("input_sequence_invalid");
    double value=raw;
    if(!std::isfinite(value)||value!=std::floor(value)||value<1.0||value>=9007199254740991.0)return failure("input_sequence_invalid");
    int64_t sequence=value;if(sequence<=admitted_sequence)return failure("stale_input_sequence");
    Variant raw_steps=body.get("steps",Variant());if(raw_steps.get_type()!=Variant::ARRAY)return failure("input_steps_invalid");
    Array steps=raw_steps;if(steps.is_empty()||steps.size()>16)return failure("input_steps_invalid");
    Array commands;double total=0.0;
    for(int64_t i=0;i<steps.size();++i){
        if(steps[i].get_type()!=Variant::DICTIONARY)return failure("input_steps_invalid");
        Dictionary step=steps[i];Variant seconds=step.get("seconds",Variant());
        if(!finite_number(seconds)||double(seconds)<=0.0||double(seconds)>0.05)return failure("input_duration_invalid");
        Variant mr=step.get("move",Variant()),lr=step.get("look",Variant());
        if(mr.get_type()!=Variant::ARRAY||lr.get_type()!=Variant::ARRAY)return failure("input_vector_shape_rejected");
        Array m=mr,l=lr;if(m.size()!=2||l.size()!=2)return failure("input_vector_shape_rejected");
        for(Variant v:{m[0],m[1],l[0],l[1]})if(!finite_number(v)||std::abs(double(v))>1.0)return failure("input_non_finite_or_out_of_range");
        Variant jump=step.get("jump",false),sprint=step.get("sprint",false);
        if(jump.get_type()!=Variant::BOOL||sprint.get_type()!=Variant::BOOL)return failure("input_flag_type_rejected");
        Vector2 move(static_cast<real_t>(double(m[0])), static_cast<real_t>(double(m[1])));if(move.length_squared()>1.000001)return failure("movement_envelope_exceeded");
        Dictionary c;c["sequence"]=sequence;c["step_index"]=commands.size();c["duration_seconds"]=double(seconds);c["consumed_seconds"]=0.0;c["seconds"]=double(seconds);c["move"]=move;c["look"]=Vector2(double(l[0]),double(l[1]));c["jump"]=jump;c["sprint"]=sprint;commands.push_back(c);total+=double(seconds);
    }
    if(total>0.2+1e-9)return failure("input_duration_exceeded");
    if(queued_seconds+total>0.25+1e-9||queue.size()+commands.size()>64)return failure("input_time_budget_exceeded");
    Dictionary last=commands[commands.size()-1];last["batch_end"]=true;
    queue.append_array(commands);queued_seconds+=total;admitted_sequence=sequence;Dictionary result;result["ok"]=true;return result;
}
Array OVMotionIngress::consume(double seconds) {
    Array result;double remaining=seconds;
    while(remaining>0.0&&!queue.is_empty()){
        Dictionary command=queue[0];double duration=std::min(remaining,double(command["seconds"]));
        progress_sequence=command["sequence"];progress_step=command["step_index"];progress_seconds=std::min(double(command["duration_seconds"]),double(command["consumed_seconds"])+duration);command["consumed_seconds"]=progress_seconds;
        bool jump=bool(command["jump"])&&!jump_held;jump_held=command["jump"];look=command["look"];
        Dictionary c;c["seconds"]=duration;c["move"]=command["move"];c["look"]=look;c["jump"]=jump;c["sprint"]=command["sprint"];c["sequence"]=command["sequence"];c["batch_end"]=bool(command.get("batch_end",false))&&progress_seconds==double(command["duration_seconds"]);result.push_back(c);
        remaining=std::max(0.0,remaining-duration);queued_seconds=std::max(0.0,queued_seconds-duration);command["seconds"]=std::max(0.0,double(command["duration_seconds"])-progress_seconds);
        if(double(command["seconds"])<=0.0){queue.pop_front();if(bool(command.get("batch_end",false)))resolved_sequence=command["sequence"];}else queue[0]=command;
    }
    if(queue.is_empty())queued_seconds=0.0;
    if(remaining>0.0){Dictionary c;c["seconds"]=remaining;c["move"]=Vector2();c["look"]=look;c["jump"]=false;c["sprint"]=false;result.push_back(c);}return result;
}
void OVControlTimeline::_bind_methods(){ClassDB::bind_static_method("OVControlTimeline",D_METHOD("partition","streams","seconds"),&OVControlTimeline::partition);}
Dictionary OVControlTimeline::partition(const Dictionary &streams,double seconds){
    Array ids=streams.keys();ids.sort();Dictionary cuts,cursors;cuts[0.0]=true;cuts[seconds]=true;
    for(int64_t i=0;i<ids.size();++i){String id=ids[i];Array commands=streams[id];double offset=0.0;
        if(commands.is_empty())return failure("control_timeline_stream_empty");
        for(int64_t index=0;index<commands.size();++index){Dictionary command=commands[index];double next=index==commands.size()-1?seconds:std::min(seconds,offset+double(command["seconds"]));if(next<=offset){Dictionary d=failure("control_timeline_resolution_exhausted");d["session_id"]=id;return d;}offset=next;cuts[offset]=true;}
        Dictionary cursor;cursor["index"]=0;cursor["start"]=0.0;cursor["end"]=commands.size()==1?seconds:double(Dictionary(commands[0])["seconds"]);cursors[id]=cursor;
    }
    Array boundaries=cuts.keys();boundaries.sort();Array result;
    for(int64_t cut=1;cut<boundaries.size();++cut){double start=boundaries[cut-1],end=boundaries[cut];Dictionary selected;
        for(int64_t i=0;i<ids.size();++i){String id=ids[i];Dictionary cursor=cursors[id];Array commands=streams[id];
            while(int64_t(cursor["index"])+1<commands.size()&&start>=double(cursor["end"])){cursor["index"]=int64_t(cursor["index"])+1;cursor["start"]=cursor["end"];cursor["end"]=int64_t(cursor["index"])==commands.size()-1?seconds:std::min(seconds,double(cursor["end"])+double(Dictionary(commands[int64_t(cursor["index"])])["seconds"]));}
            Dictionary c=Dictionary(commands[int64_t(cursor["index"])]).duplicate();c["interval_index"]=cursor["index"];c["interval_seconds"]=double(c["seconds"]);c["interval_start"]=start==double(cursor["start"]);c["interval_end"]=end==double(cursor["end"]);c["seconds"]=end-start;c["jump"]=bool(c["jump"])&&bool(c["interval_start"]);c["batch_end"]=bool(c.get("batch_end",false))&&bool(c["interval_end"]);selected[id]=c;
        }
        Dictionary slice;slice["seconds"]=end-start;slice["commands"]=selected;result.push_back(slice);
    }
    Dictionary d;d["ok"]=true;d["slices"]=result;return d;
}
void OVStaticMotion::_bind_methods(){ClassDB::bind_static_method("OVStaticMotion",D_METHOD("resolve","origin","displacement","grounded","query"),&OVStaticMotion::resolve);}
Dictionary OVStaticMotion::resolve(Vector3 origin,Vector3 displacement,bool grounded,const Callable &query){
    auto call=[&](Vector3 p,Vector3 d,bool g){Array args;args.push_back(p);args.push_back(d);args.push_back(g);Variant v=query.callv(args);return v.get_type()==Variant::DICTIONARY?Dictionary(v):failure("static_query_invalid");};
    Dictionary direct=call(origin,displacement,grounded);if(bool(direct.get("ok",false))||!can_slide(direct))return direct;
    Vector3 position=origin;bool on_ground=grounded;
    for(int axis:{1,0,2}){Vector3 component;component[axis]=displacement[axis];Dictionary slide=call(position,component,on_ground);if(bool(slide.get("ok",false))){position=slide["position"];on_ground=slide.get("grounded",false);}else if(!can_slide(slide))return slide;}
    Dictionary result;result["ok"]=true;result["position"]=position;result["grounded"]=on_ground;return result;
}
}
void register_control_admission(){godot::ClassDB::register_class<godot::OVMotionIngress>();godot::ClassDB::register_class<godot::OVControlTimeline>();godot::ClassDB::register_class<godot::OVStaticMotion>();}

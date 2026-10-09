use oxicuda_snn::{handle::LcgRng, layer::recurrent::SpikingRecurrent, neuron::lif::LifConfig, training::eprop::{EligibilityTraces,EpropConfig,update_eligibility_traces,compute_weight_update,apply_weight_update}};
#[test]
fn recurrence_changes_next_action_signal_without_new_input() {
 let mut rng=LcgRng::new(1);
 let mut net=SpikingRecurrent::new(1,1,LifConfig::default(),&mut rng);
 net.w_in[0]=2.0; net.w_rec[0]=2.0;
 let mut control=net.clone(); control.w_rec[0]=0.0;
 let mut out=[0.0]; let mut base=[0.0];
 net.forward_step(&[1.0],&mut out).unwrap(); control.forward_step(&[1.0],&mut base).unwrap();
 assert_eq!(out,[1.0]); assert_eq!(base,[1.0]);
 net.forward_step(&[0.0],&mut out).unwrap(); control.forward_step(&[0.0],&mut base).unwrap();
 assert_eq!(out,[1.0]); assert_eq!(base,[0.0]);
 assert_eq!(net.w_rec[0],2.0);
}
#[test]
fn delayed_credit_preserves_sign_and_zero_signal_freezes_weights() {
 let cfg=EpropConfig{f_reg:0.0,..Default::default()};
 let mut trace=EligibilityTraces::new(1,1);
 update_eligibility_traces(&mut trace,&[1.0],&[0.0],&[0.9],1.0,&cfg).unwrap();
 for _ in 0..5 {update_eligibility_traces(&mut trace,&[0.0],&[0.0],&[0.9],1.0,&cfg).unwrap();}
 assert!(trace.e[0]>0.0);
 for sign in [-1.0,0.0,1.0] {
  let dw=compute_weight_update(&trace,&[sign],&[0.9],&[0.0],1.0,&cfg).unwrap();
  let mut w=[0.5]; apply_weight_update(&mut w,&dw,&cfg).unwrap();
  if sign==0.0 {assert_eq!(w,[0.5]);} else {assert!((w[0]-0.5)*sign>0.0);}
 }
}

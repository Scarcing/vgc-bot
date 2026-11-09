"""Typed Pokemon attention, dedicated preview scoring and candidate-aware class allocation."""
import torch
from torch import nn


class Policy5(nn.Module):
    def __init__(self, config):
        super().__init__()
        h=config['hidden'];self.hidden=h
        self.token=nn.Linear(168,h)
        self.role=nn.Embedding(2,h)
        layer=nn.TransformerEncoderLayer(h,config.get('heads',4),h*3,dropout=0.,batch_first=True,norm_first=False)
        self.attention=nn.TransformerEncoder(layer,config.get('layers',2),enable_nested_tensor=False)
        self.observation=nn.Sequential(nn.Linear(1152,h),nn.Tanh())
        self.fuse=nn.Sequential(nn.Linear(h*3,h),nn.Tanh())
        self.beliefs=nn.Linear(72,h)
        nn.init.zeros_(self.beliefs.weight);nn.init.zeros_(self.beliefs.bias)
        self.memory=nn.GRUCell(h,h)
        self.action=nn.Sequential(nn.Linear(config['action_dim'],h),nn.Tanh())
        self.score=nn.Sequential(nn.Linear(h*3,h),nn.Tanh(),nn.Linear(h,1))
        self.preview_score=nn.Sequential(nn.Linear(h*3,h),nn.Tanh(),nn.Linear(h,1))
        self.value=nn.Linear(h,1)
        self.class_score=nn.Sequential(nn.Linear(h*2,h),nn.Tanh(),nn.Linear(h,1))
        self.register_buffer('roles',torch.tensor([0]*6+[1]*6),persistent=False)

    def forward_batch(self,observation,actions,hidden,mask,classes):
        if observation.shape[-1]!=3241:raise ValueError('Wrong stage-five observation')
        tokens=observation[:,1152:3168].reshape(-1,12,168)
        encoded=self.attention(self.token(tokens)+self.role(self.roles)[None])
        fused=self.fuse(torch.cat([self.observation(observation[:,:1152]),encoded[:,:6].mean(1),encoded[:,6:].mean(1)],-1))
        state=self.memory(fused+self.beliefs(observation[:,3169:]),hidden)
        action=self.action(actions);expanded=state[:,None].expand_as(action)
        interaction=torch.cat([expanded,action,expanded*action],-1)
        preview=observation[:,3168].bool()
        raw=torch.where(preview[:,None],self.preview_score(interaction).squeeze(-1),self.score(interaction).squeeze(-1)).float()
        masses=[];gates=[]
        for c in range(3):
            available=mask&(classes==c)
            masses.append(torch.logsumexp(raw.masked_fill(~available,-1e9),1))
            pooled=action.masked_fill(~available[:,:,None],-1e9).max(1).values
            pooled=torch.where(available.any(1)[:,None],pooled,torch.zeros_like(pooled))
            gates.append(self.class_score(torch.cat([state,pooled],-1)).squeeze(-1))
        mass=torch.stack(masses,1);gate=torch.stack(gates,1)
        battle=raw-mass.gather(1,classes)+gate.gather(1,classes)
        logits=torch.where(preview[:,None],raw,battle).masked_fill(~mask,-torch.inf)
        return torch.distributions.Categorical(logits=logits),self.value(state).squeeze(-1),state


def migrate_stage4(model,old):
    """Explicit tensor mapping; preserve useful battle weights and reset preview certainty."""
    state=model.state_dict();copied=[]
    for name,value in old.items():
        if name in ('token.weight','action.0.weight'):continue
        if name in state and state[name].shape==value.shape:state[name]=value.clone();copied.append(name)
    state['token.weight'].zero_()
    state['token.weight'][:,:60]=old['token.weight'][:,:60]
    state['token.weight'][:,67:70]=old['token.weight'][:,60:63]
    state['token.weight'][:,72:168]=old['token.weight'][:,64:160]
    state['action.0.weight'].zero_();state['action.0.weight'][:,:468]=old['action.0.weight']
    state['preview_score.2.weight'].zero_();state['preview_score.2.bias'].zero_()
    model.load_state_dict(state)
    return {'mapped_parameters':copied,'new_belief_projection':'zero initialized','new_action_features':'zero initialized',
            'preview_head':'last linear layer reset to uniform logits','optimizer':'new Adam state for changed encoding'}

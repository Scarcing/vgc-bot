"""Stage-five transfer with explicit public sheets and player-filtered set history."""
import torch
from torch import nn
from .model5 import Policy5

ENCODING='ots-v6-sheet576-match128-bo3-gru-v1'


class Policy6(Policy5):
    def __init__(self,config):
        super().__init__(config)
        self.open_info=nn.Linear(704,self.hidden)
        nn.init.zeros_(self.open_info.weight)
        nn.init.zeros_(self.open_info.bias)

    def forward_batch(self,observation,actions,hidden,mask,classes):
        if observation.shape[-1]!=3945:raise ValueError('Wrong stage-six observation')
        tokens=observation[:,1152:3168].reshape(-1,12,168)
        encoded=self.attention(self.token(tokens)+self.role(self.roles)[None])
        fused=self.fuse(torch.cat([self.observation(observation[:,:1152]),encoded[:,:6].mean(1),encoded[:,6:].mean(1)],-1))
        state=self.memory(fused+self.beliefs(observation[:,3169:3241])+self.open_info(observation[:,3241:]),hidden)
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


def migrate_stage5(model,state):
    missing,unexpected=model.load_state_dict(state,strict=False)
    if missing!=['open_info.weight','open_info.bias'] or unexpected:
        raise ValueError(f'Unsupported stage-five migration: {missing}, {unexpected}')
    return {'copied':'All stage-five parameters','new_projection':'zero initialized','optimizer':'fresh Adam',
            'trainable':'All parameters, including encoder, preview, memory and new projection'}

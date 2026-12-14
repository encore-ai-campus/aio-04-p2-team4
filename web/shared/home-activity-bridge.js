"use strict";

// Team auth supplies its current access token. Tokens are neither copied from
// the demo nor stored by this feature. A callback supports token refresh.
function featureAuthHeaders() {
  const token = window.aimealIntegration?.getAccessToken?.();
  return typeof token === 'string' && token ? {Authorization:'Bearer ' + token} : {};
}
function featureApiPath(path) {
  if (path.startsWith('/api/home/') || path.startsWith('/api/activity/')) return path;
  if (/^\/api\/fridges\/[^/]+\/activities(?:[/?]|$)/.test(path)) return path.replace('/api/','/api/activity/');
  if (path.startsWith('/api/')) return path.replace('/api/','/api/home/');
  return path;
}
function openTeamFeature(feature, detail={}) {
  if (typeof window.aimealIntegration?.navigate === 'function') {
    window.aimealIntegration.navigate(feature,detail); return;
  }
  window.dispatchEvent(new CustomEvent('aimeal:team-navigation',{detail:{feature,...detail}}));
  showPanel(choices[feature]?.[0] || '계정', '<p class="detail">팀의 해당 화면과 연결할 위치입니다.</p>');
}
showLogin = () => openTeamFeature('login');
showMyPage = () => openTeamFeature('profile');
showSharing = () => openTeamFeature('share');
showSharingSettings = () => openTeamFeature('sharing-settings');
showMemberProfile = member => openTeamFeature('profile',{member});
showInviteForm = () => openTeamFeature('share');
showFridge = () => openTeamFeature('fridge',{fridgeId:activeFridge});
showShopping = () => openTeamFeature('shopping');
showBudget = () => openTeamFeature('budget');
showRecommendations = () => openTeamFeature('recipes');
showRecipe = recipe => openTeamFeature('recipes',{recipeId:recipe.id});
showInvitePreview = invitation => openTeamFeature('share',{invitation});
window.addEventListener('aimeal:auth-changed', () => sessionBootstrap().catch(error => notify(error.message)));
document.addEventListener('click', event => {
  const button = event.target.closest('[data-invite-response]');
  if (button) openTeamFeature('share',{invitationId:Number(button.dataset.inviteResponse),response:button.dataset.response});
});

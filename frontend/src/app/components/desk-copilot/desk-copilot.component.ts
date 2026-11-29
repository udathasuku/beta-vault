import { Component, EventEmitter, Input, OnInit, Output, signal } from '@angular/core';
import { CommonModule } from '@angular/common';

export interface Attachment {
  name: string;
  type: 'text' | 'image';
  url?: string;
}

export interface ChatMessage {
  role: 'user' | 'agent';
  text: string;
  attachments?: Attachment[];
}

@Component({
  selector: 'app-desk-copilot',
  standalone: true,
  imports: [CommonModule],
  styleUrls: ['./desk-copilot.component.scss'],
  template: `
    <div class="copilot-container" (paste)="onPaste($event)">
      <!-- Chat Messages Area -->
      <div class="chat-messages">
        @for (msg of chatMessages(); track $index) {
          <div class="message-wrapper" [ngClass]="msg.role">
            <div class="message-bubble" [ngClass]="msg.role">
              <p class="message-text">{{msg.text}}</p>
              @if (msg.attachments && msg.attachments.length > 0) {
                <div class="attachments-list">
                  @for (att of msg.attachments; track att.name) {
                    @if (att.type === 'image') {
                      <div class="message-image-container">
                        <img [src]="att.url" [alt]="att.name" class="message-image" (click)="openFullScreenImage(att.url)">
                        <span class="image-caption">{{att.name}}</span>
                      </div>
                    } @else {
                      <span class="attachment-chip">
                        <svg fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15.172 7l-6.586 6.586a2 2 0 102.828 2.828l6.414-6.586a4 4 0 00-5.656-5.656l-6.415 6.585a6 6 0 108.486 8.486L20.5 13"></path></svg>
                        {{att.name}}
                      </span>
                    }
                  }
                </div>
              }
            </div>
            <span class="message-sender">{{msg.role === 'user' ? 'You' : agentName}}</span>
          </div>
        }
        @if (isAgentTyping()) {
          <div class="message-wrapper agent">
            <div class="typing-indicator">
              <div class="dot"></div>
              <div class="dot"></div>
              <div class="dot"></div>
            </div>
          </div>
        }
      </div>

      <!-- Chat Input Area -->
      <div class="chat-input-area">
        
        <!-- Pending Attachments Display -->
        @if (pendingAttachments().length > 0) {
          <div class="pending-attachments">
            @for (att of pendingAttachments(); track att.name) {
              <span class="pending-chip" [class.image-chip]="att.type === 'image'">
                @if (att.type === 'image') {
                  <img [src]="att.url" class="pending-image-preview">
                } @else {
                  <svg fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15.172 7l-6.586 6.586a2 2 0 102.828 2.828l6.414-6.586a4 4 0 00-5.656-5.656l-6.415 6.585a6 6 0 108.486 8.486L20.5 13"></path></svg>
                }
                <span class="chip-text">{{att.name}}</span>
                <button type="button" (click)="removeAttachment(att)" class="remove-btn">
                  <svg fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12"></path></svg>
                </button>
              </span>
            }
          </div>
        }

        <div class="quick-actions">
          <button type="button" (click)="attachToChat('GEX Profile')" class="action-btn">
            <svg fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z"></path></svg>
            + GEX
          </button>
          <button type="button" (click)="attachToChat('DP Levels')" class="action-btn">
            <svg fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13 7h8m0 0v8m0-8l-8 8-4-4-6 6"></path></svg>
            + DP Levels
          </button>
          <button type="button" (click)="attachToChat('Algo Flow')" class="action-btn">
            <svg fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z"></path></svg>
            + Algo Flow
          </button>
        </div>
        
        <div class="input-wrapper">
          <button type="button" class="upload-btn" (click)="fileInput.click()" title="Upload image or chart">
            <svg fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14m-6-6h.01M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v12a2 2 0 002 2z"></path></svg>
          </button>
          <input type="file" #fileInput style="display: none;" (change)="onFileSelected($event)" accept="image/*">

          <input type="text" [value]="chatInput()" (input)="onChatInput($event)" (keyup.enter)="sendChatMessage()"
                 placeholder="Type context, spot price, or paste chart/image..."
                 class="chat-input">
          <button type="button" (click)="sendChatMessage()" [disabled]="!chatInput() && pendingAttachments().length === 0"
                  class="send-btn">
            <svg fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 19l9 2-9-18-9 18 9-2zm0 0v-8"></path></svg>
          </button>
        </div>
      </div>
    </div>

    <!-- Fullscreen Lightbox Modal -->
    <div class="lightbox-modal" *ngIf="fullScreenImageUrl()" (click)="fullScreenImageUrl.set(null)">
      <div class="lightbox-content" (click)="$event.stopPropagation()">
        <img [src]="fullScreenImageUrl()" class="lightbox-image">
        <button class="lightbox-close" (click)="fullScreenImageUrl.set(null)">&times;</button>
      </div>
    </div>
  `
})
export class DeskCopilotComponent implements OnInit {
  @Input() agentName: string = 'BetaVault PM Agent';
  @Input() initialGreeting: string = 'PM Engine initialized. Provide current price action, GEX limits, Dark Pool prints, or Algo Flow to prime my generation engine before deployment.';
  
  @Output() strategiesRecommended = new EventEmitter<string[]>();

  // Chat Copilot State
  chatMessages = signal<ChatMessage[]>([]);
  chatInput = signal('');
  pendingAttachments = signal<Attachment[]>([]);
  isAgentTyping = signal(false);
  fullScreenImageUrl = signal<string | null>(null);

  ngOnInit() {
    this.chatMessages.set([{ role: 'agent', text: this.initialGreeting }]);
  }

  // Chat Copilot Handlers
  onChatInput(event: Event) {
    this.chatInput.set((event.target as HTMLInputElement).value);
  }

  attachToChat(type: string) {
    if (!this.pendingAttachments().some(a => a.name === type)) {
      this.pendingAttachments.update(att => [...att, { name: type, type: 'text' }]);
      
      // Auto-populate some context text based on attachment for simulation convenience
      if (type === 'GEX Profile' && !this.chatInput()) {
         this.chatInput.set('High positive gamma concentration at 5500. Spot price is currently 5480.');
      } else if (type === 'DP Levels' && !this.chatInput()) {
         this.chatInput.set('Massive dark pool prints detected at 5450 support node.');
      } else if (type === 'Algo Flow' && !this.chatInput()) {
         this.chatInput.set('Net bearish algo flow on the 1hr timeframe, but seeing bullish divergence on the 15m.');
      }
    }
  }

  removeAttachment(attToRemove: Attachment) {
    this.pendingAttachments.update(att => att.filter(t => t.name !== attToRemove.name));
  }

  // Clipboard paste handler
  onPaste(event: ClipboardEvent) {
    const items = event.clipboardData?.items;
    if (!items) return;
    
    for (let i = 0; i < items.length; i++) {
      if (items[i].type.indexOf('image') !== -1) {
        const file = items[i].getAsFile();
        if (file) {
          event.preventDefault(); // Stop default paste text insertion
          this.processImageFile(file);
        }
      }
    }
  }

  // File selector handler
  onFileSelected(event: Event) {
    const target = event.target as HTMLInputElement;
    const file = target.files?.[0];
    if (file) {
      this.processImageFile(file);
      target.value = ''; // Reset input so same file can be uploaded again
    }
  }

  private processImageFile(file: File) {
    const reader = new FileReader();
    reader.onload = (e: any) => {
      const imgUrl = e.target.result;
      const count = this.pendingAttachments().filter(a => a.type === 'image').length + 1;
      const imgName = file.name || `Pasted Chart ${count}`;
      
      this.pendingAttachments.update(att => [
        ...att,
        { name: imgName, type: 'image', url: imgUrl }
      ]);
    };
    reader.readAsDataURL(file);
  }

  openFullScreenImage(url?: string) {
    if (url) {
      this.fullScreenImageUrl.set(url);
    }
  }

  sendChatMessage() {
    const text = this.chatInput().trim();
    const attachments = this.pendingAttachments();

    if (!text && attachments.length === 0) return;

    // Add user message
    this.chatMessages.update(msgs => [...msgs, { role: 'user', text, attachments }]);
    this.chatInput.set('');
    this.pendingAttachments.set([]);
    this.isAgentTyping.set(true);

    // Simulate Agent Analysis & Strategy Auto-Selection
    setTimeout(() => {
      let responseText = 'Context received and assimilated. I will monitor these technical parameters.';
      let strategiesToEnable: string[] = [];

      const lowerText = text.toLowerCase();
      const hasImage = attachments.some(a => a.type === 'image');
      const attachmentNames = attachments.map(a => a.name);

      if (hasImage) {
         responseText = 'Pasted chart context received. Spot price appears to be testing a key structural floor. The chart pattern displays bullish divergence with support holding. I recommend prioritizing a ZEBRA strategy (stock replacement) to capture directional delta moves or a ratio spread to exploit high implied volatility.';
         strategiesToEnable = ['ZEBRA', 'RATIO_SPREAD'];
      } else if (attachmentNames.includes('GEX Profile') || lowerText.includes('gamma') || lowerText.includes('5500')) {
         responseText = 'Analyzed GEX Profile: The 5500 Gamma wall acts as a strong macro ceiling. I recommend prioritizing Iron Condors or Jade Lizards to capitalize on the upper bound resistance while eliminating tail risk. I have adjusted my strategy scoring matrix to favor neutral/bearish premium collection.';
         strategiesToEnable = ['IRON_CONDOR', 'JADE_LIZARD'];
      } else if (attachmentNames.includes('DP Levels') || lowerText.includes('dark pool') || lowerText.includes('support')) {
         responseText = 'Dark pool support at 5450 confirmed. This provides a high-conviction structural floor. I will prioritize Short Puts and Ratio Spreads targeting the 5450-5400 zone to leverage this institutional support wall.';
         strategiesToEnable = ['RATIO_SPREAD', 'SHORT_PUT'];
      } else if (attachmentNames.includes('Algo Flow') || lowerText.includes('divergence') || lowerText.includes('chop')) {
         responseText = 'Algo divergence noted. Short-term chop expected before a macro trend resolution. A Broken Wing Butterfly or Zebra stock replacement fits this regime by limiting directional drag and hedging extrinsic decay.';
         strategiesToEnable = ['BROKEN_WING_BUTTERFLY', 'ZEBRA'];
      }

      // Emit the recommended strategies to the parent component
      if (strategiesToEnable.length > 0) {
        this.strategiesRecommended.emit(strategiesToEnable);
      }

      this.chatMessages.update(msgs => [...msgs, { role: 'agent', text: responseText }]);
      
      // Scroll to bottom of chat
      setTimeout(() => {
        const chatContainers = document.querySelectorAll('.chat-messages');
        chatContainers.forEach(container => container.scrollTop = container.scrollHeight);
      }, 50);

      this.isAgentTyping.set(false);
    }, 1800);
  }

  public resetChat() {
    this.chatMessages.set([{ role: 'agent', text: this.initialGreeting }]);
    this.chatInput.set('');
    this.pendingAttachments.set([]);
  }
}
